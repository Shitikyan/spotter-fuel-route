"""Load the fuel price CSV into the database, geocoding every station offline.

    python manage.py load_stations [--csv path/to/fuel-prices.csv]

* Rows are deduplicated by OPIS Truckstop ID, keeping the cheapest retail price.
* Stations are geocoded to their town using the bundled gazetteer (no API calls).
* Non-US rows (Canadian provinces) and stations whose town cannot be found are skipped.
"""
import csv
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from planner.models import FuelStation
from planner.services.gazetteer import US_STATES, get_gazetteer
from planner.services.station_index import invalidate_station_index


class Command(BaseCommand):
    help = 'Load and geocode fuel stations from the price CSV.'

    def add_arguments(self, parser):
        parser.add_argument('--csv', type=Path,
                            default=Path(settings.DATA_DIR) / 'fuel-prices-for-be-assessment.csv')

    def handle(self, *args, **opts):
        gazetteer = get_gazetteer()
        best: dict[int, dict] = {}
        non_us = 0
        with open(opts['csv'], encoding='utf-8-sig', newline='') as fh:
            for row in csv.DictReader(fh):
                state = row['State'].strip().upper()
                if state not in US_STATES:
                    non_us += 1
                    continue
                opis_id = int(row['OPIS Truckstop ID'])
                price = Decimal(row['Retail Price'].strip())
                if opis_id not in best or price < best[opis_id]['price']:
                    best[opis_id] = {
                        'opis_id': opis_id,
                        'name': row['Truckstop Name'].strip(),
                        'address': row['Address'].strip(),
                        'city': row['City'].strip(),
                        'state': state,
                        'rack_id': int(row['Rack ID']),
                        'price': price,
                    }

        stations, unmatched = [], []
        for rec in best.values():
            place = gazetteer.lookup(rec['city'], rec['state'])
            if place is None:
                unmatched.append(f"{rec['city']}, {rec['state']}")
                continue
            stations.append(FuelStation(latitude=place.lat, longitude=place.lon, **rec))

        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations, batch_size=1000)
        invalidate_station_index()

        self.stdout.write(self.style.SUCCESS(
            f'Loaded {len(stations)} US stations '
            f'({non_us} non-US rows skipped, {len(unmatched)} stations not geocoded).'))
        if unmatched and opts['verbosity'] > 1:
            self.stdout.write('Not geocoded: ' + '; '.join(sorted(set(unmatched))))
