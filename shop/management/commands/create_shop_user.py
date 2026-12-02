from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from shop.models import Profile


class Command(BaseCommand):
    help = "Create or update a real Owner or Cashier account"

    def add_arguments(self, parser):
        parser.add_argument("username", type=str, help="Login username")
        parser.add_argument("password", type=str, help="Account password")
        parser.add_argument(
            "--role",
            type=str,
            choices=["owner", "cashier"],
            required=True,
            help="User role: owner or cashier",
        )
        parser.add_argument(
            "--superuser",
            action="store_true",
            help="Grant Django admin / superuser access",
        )

    def handle(self, *args, **options):
        username = options["username"].strip()
        password = options["password"]
        role = options["role"]
        make_superuser = options["superuser"]

        if not username or not password:
            raise CommandError("Username and password are required.")

        user, created = User.objects.get_or_create(username=username)
        user.set_password(password)
        user.is_staff = make_superuser
        user.is_superuser = make_superuser
        user.save()

        Profile.objects.update_or_create(
            user=user,
            defaults={"role": role},
        )

        action = "Created" if created else "Updated"
        self.stdout.write(
            self.style.SUCCESS(f"{action} {role} account: '{username}'")
        )