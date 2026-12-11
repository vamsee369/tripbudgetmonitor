# Trip Budget Monitor

A Django web app for tracking money on group trips. You create a trip, add the people going, log expenses as they happen, and at the end the app tells everyone exactly who owes whom. I built it because splitting costs on trips with friends always ended up in a messy WhatsApp group and a lot of "wait, who paid for the cab?"

Live version: https://tripexpensetracker.onrender.com

## What it does

**Trips and people**
- Create trips with a destination, dates, total budget and a list of participants
- Optional daily spending limit (with a choice to leave accommodation out of it)
- Cover photo for each trip, with position and zoom controls
- Invite friends through a share link, or give existing users view / edit access
- Trip members can link themselves to their own account so "My Balance" shows only their share

**Expenses**
- Add expenses with category, payment mode (UPI / Cash / Card), who paid, date and location
- Upload a receipt and let OCR (Tesseract) read the merchant, amount and GST for you
- Mark expenses as favourites or recurring
- Works offline: expenses you add without a connection are saved on the phone and synced when you're back online

**Budgets and alerts**
- Overall trip budget plus separate budgets per category
- Alerts at 70, 80, 90 and 100 percent so you know before you overspend
- A "safe to spend today" figure based on what's left

**Splitting and settling up**
- Split a bill equally, by exact amounts, or by shares
- Paise-level accuracy, so the parts always add up to the total
- Settlement screen shows the simplest set of payments to clear everyone's debts
- Pay through UPI: it builds a `upi://pay` link and QR code for each payment
- Mark payments as paid, or let the person who owes claim it and the receiver confirm

**Insights and extras**
- Dashboard with spending by category, person and day
- Spending heatmap calendar
- Map of where money was spent
- Historical weather for the trip destination (Open-Meteo, destination looked up through OpenStreetMap)
- Packing checklist
- Photo and video links page, so trip memories sit next to the expenses
- Activity feed for each trip
- Export a trip's expenses as a PDF

**PWA**
- Installable on a phone, has a manifest, a service worker and an offline page

## Tech used

- Python, Django 5.2
- PostgreSQL (I use Neon), through `dj-database-url`
- Gunicorn + WhiteNoise for serving on Render
- Cloudinary for uploaded images (receipts, covers)
- Tesseract + `pytesseract` + `pdf2image` for receipt OCR
- WeasyPrint for PDF export
- `qrcode` for UPI QR codes
- Django Jazzmin for the admin panel
- Plain HTML/CSS/JS templates, no frontend framework

## Project layout

```
tripbudgetmonitor/   project settings, root urls, wsgi/asgi
accounts/            login, signup, logout
trip/                the main app
  models.py          Trip, Expense, SplitBill, SettlementPayment, TripMember, ...
  views.py           all the page and AJAX views
  budget_utils.py    alert levels, category progress, daily safe-to-spend
  settlement_utils.py  split and settlement maths (plain Decimal, no Django)
  upi_utils.py       UPI ID validation, payment links, QR
  members.py         linking trip members to user accounts
  templates/trip/    the page templates
static/              manifest, service worker, offline sync script, icons
templates/           404, 403 and offline pages
```

## Running it locally

You'll need Python 3.11 or newer, a PostgreSQL database, and a Cloudinary account (the free tier is fine).

```bash
git clone https://github.com/<your-username>/tripbudgetmonitor.git
cd tripbudgetmonitor

python -m venv venv
source venv/bin/activate        # on Windows: venv\Scripts\activate

pip install -r requirements.txt
```

Create a `.env` file in the project root:

```
SECRET_KEY=some-long-random-string
DATABASE_URL=postgres://user:password@host:5432/dbname
CLOUDINARY_CLOUD_NAME=your_cloud_name
CLOUDINARY_API_KEY=your_api_key
CLOUDINARY_API_SECRET=your_api_secret

# only if tesseract isn't on your PATH
TESSERACT_PATH=C:\Program Files\Tesseract-OCR\tesseract.exe
```

Then:

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

A few things to know before the first run:

- `DEBUG` is set to `False` in `settings.py`, and with that the app forces HTTPS. For local work, change it to `True` temporarily or you'll get redirected to `https://localhost`.
- Receipt OCR needs the Tesseract program installed on your machine, not just the Python package.
- PDF export through WeasyPrint needs a few system libraries (Pango and friends). See the WeasyPrint docs for your OS.
- If you deploy under your own domain, add it to `ALLOWED_HOSTS` in `settings.py`.
- The admin panel lives at a custom URL, set in `tripbudgetmonitor/urls.py`, not at `/admin/`.

## Running the tests

```bash
python manage.py test
```

Tests cover budgets, trip members, settlements, UPI helpers, and the travel memories page.

## Deploying (Render + Neon)

1. Create a PostgreSQL database on Neon and copy its connection string.
2. Create a new Web Service on Render from this repo.
3. Build command: `pip install -r requirements.txt && python manage.py collectstatic --noinput`
4. Start command comes from the `Procfile`: `gunicorn tripbudgetmonitor.wsgi`
5. Add the environment variables from the `.env` section above.
6. Run `python manage.py migrate` once from the Render shell.

For OCR to work on Render, Tesseract has to be installed in the build environment (a Dockerfile or a build script that installs it).

## Things I'd like to add

- Multi-currency support
- Email or push reminders for pending settlements
- A proper API so a mobile app could use it

## Author

Built by Vamsee as a personal project.


## 🔔 Notifications

In-app bell + inbox, phone/desktop push (PWA), and scheduled reminders.

**What is sent** (each type can be switched off in `/notifications/settings/`):
expenses (new, big, duplicate) · budget (70/80/90/100/125/150 %, category budgets, daily limit, budget edits, pace warning) ·
payments (split created, paid, "I've paid" claim, confirmed, rejected, withdrawn, undone, UPI added, all settled up, dues and pending reminders) ·
photos (new photo/video links, new cover) · trip (edited, countdown, daily brief, last day, trip over, birthdays, checklist) ·
people (access granted/changed/removed, someone joined, account linked) · reminders (evening summary, nothing logged today, recurring expense due, expiring invite).