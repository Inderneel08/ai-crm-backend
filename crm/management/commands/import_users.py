from django.core.management.base import BaseCommand
import csv
from django.contrib.auth.models import User
from django.db import transaction

class Command(BaseCommand):
    help = "Import users from a CSV file"

    def handle(self, *args, **options):
        csv_file = r"C:\Users\inder\Desktop\ai-crm-backend\data\synthetic_users.csv"

        created_count = 0
        skipped_count = 0

        with open(csv_file, mode="r", encoding="utf-8-sig") as file:
            reader = csv.DictReader(file)

            for row in reader:

                username = row["username"].strip()
                email = row["email"].strip()
                password = "Naina@1975"
                first_name = row["first_name"].strip()
                last_name = row["last_name"].strip()

                if User.objects.filter(username=username).exists():
                    skipped_count += 1
                    continue

                with transaction.atomic():
                    User.objects.create_user(
                        username=username,
                        email=email,
                        password=password,
                        first_name=first_name,
                        last_name=last_name
                    )

                created_count += 1

            self.stdout.write(
                self.style.SUCCESS(
                    f"Imported: {created_count}, Skipped: {skipped_count}"
                )
            )














