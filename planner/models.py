from django.db import models


class FuelStation(models.Model):
    """One physical truck stop (deduplicated by OPIS id, cheapest rack price kept)."""

    opis_id = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255)
    city = models.CharField(max_length=128)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField()
    price = models.DecimalField(max_digits=7, decimal_places=4, help_text='USD per gallon')
    latitude = models.FloatField()
    longitude = models.FloatField()

    class Meta:
        ordering = ['price']

    def __str__(self) -> str:
        return f'{self.name} ({self.city}, {self.state}) ${self.price}'
