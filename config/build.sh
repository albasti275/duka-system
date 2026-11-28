#!/usr/bin/env bash
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate

python manage.py shell -c "
from django.contrib.auth.models import User
from shop.models import Profile

owner_user, _ = User.objects.get_or_create(username='owner_demo')
owner_user.set_password('OwnerPass123!')
owner_user.is_staff = True
owner_user.is_superuser = True
owner_user.save()
Profile.objects.update_or_create(user=owner_user, defaults={'role': 'owner'})

cashier_user, _ = User.objects.get_or_create(username='cashier_demo')
cashier_user.set_password('CashierPass123!')
cashier_user.is_staff = False
cashier_user.is_superuser = False
cashier_user.save()
Profile.objects.update_or_create(user=cashier_user, defaults={'role': 'cashier'})
print('Akaunti za majaribio zimetengenezwa!')
"