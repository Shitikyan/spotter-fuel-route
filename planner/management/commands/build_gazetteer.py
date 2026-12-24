"""Build data/us_places.csv.gz from the GeoNames US dump.

    curl -LO https://download.geonames.org/export/dump/US.zip && unzip US.zip US.txt
    python manage.py build_gazetteer US.txt

The generated file is committed to the repo, so this only needs re-running to refresh it.
"""
import csv
import re
import gzip
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from planner.services.gazetteer import GAZETTEER_FILE, US_STATES

# Populated places; drop abandoned/historical/destroyed/religious ones.
EXCLUDED_CODES = {'PPLQ', 'PPLH', 'PPLW', 'PPLCH'}
# New England / Midwest "towns" and townships are admin areas (ADM3) in GeoNames,
# e.g. "Town of East Lyme". They are added with a lower priority than real places.
ADMIN_PREFIX = re.compile(r'^(Town|Township|City|Village|Borough|Charter Township) of ')


class Command(BaseCommand):
    help = 'Build the offline US gazetteer from a GeoNames US.txt dump.'

    def add_arguments(self, parser):
        parser.add_argument('geonames_txt', type=Path)

    def handle(self, *args, geonames_txt: Path, **opts):
        out_path = Path(settings.DATA_DIR) / GAZETTEER_FILE
        written = 0
        with open(geonames_txt, encoding='utf-8') as src, \
                gzip.open(out_path, 'wt', encoding='utf-8', newline='') as dst:
            writer = csv.writer(dst)
            writer.writerow(['name', 'ascii_name', 'state', 'lat', 'lon', 'population', 'kind'])
            for line in src:
                f = line.rstrip('\n').split('\t')
                if f[10] not in US_STATES:
                    continue
                if f[6] == 'P' and f[7] not in EXCLUDED_CODES:
                    name, ascii_name, kind = f[1], f[2], 'P'
                elif f[7] == 'ADM3' and ADMIN_PREFIX.match(f[1]):
                    name, ascii_name, kind = ADMIN_PREFIX.sub('', f[1]), ADMIN_PREFIX.sub('', f[2]), 'A'
                else:
                    continue
                writer.writerow([name, ascii_name, f[10], f'{float(f[4]):.5f}', f'{float(f[5]):.5f}',
                                 f[14] or 0, kind])
                written += 1
        self.stdout.write(self.style.SUCCESS(f'Wrote {written} places to {out_path}'))
