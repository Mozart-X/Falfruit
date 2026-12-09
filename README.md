## Proprietary Software License

**Copyright © 2026 Mozart-X. All Rights Reserved.**

This software is publicly available for viewing and educational inspection purposes only.

### Permitted

- Viewing and reading the source code.
- Exploring the software architecture for evaluation.
- Referencing this repository as a portfolio project.

### Prohibited Without Prior Written Permission

- Copying or reproducing the source code.
- Modifying or creating derivative works.
- Redistributing or republishing the software.
- Deploying, hosting, or using the software in production.
- Commercial or private use.
- Incorporating any portion of this software into another project.

---

No license or other rights are granted by making this repository publicly accessible.

Any unauthorized use, reproduction, modification, or distribution is prohibited.

For commercial licensing, deployment permissions, or other usage requests, contact the repository owner through GitHub.

**All rights reserved.**

# 🍎 Falfruit — Django Website

A professional, fully Django-editable landing page for Falfruit premium fruit business.

---

## 📁 Project Structure

```
falfruit/
├── falfruit/               # Django project config
│   ├── settings.py         # All settings
│   ├── urls.py             # URL routing
│   ├── wsgi.py / asgi.py
├── core/                   # Main app
│   ├── models.py           # ALL editable site content
│   ├── admin.py            # Rich admin panel config
│   ├── views.py            # Home view + products JSON API
│   ├── urls.py             # App routes
│   ├── context_processors.py  # Injects settings into every template
│   ├── templates/core/
│   │   └── index.html      # Main page template
│   ├── static/
│   │   ├── css/main.css    # All styles
│   │   └── js/main.js      # Frontend logic
│   └── fixtures/
│       └── initial_data.json  # Seed data
├── media/                  # Uploaded files (logos etc.)
├── requirements.txt
├── .env.example            # Copy to .env and fill in
└── manage.py
```

---

## 🚀 Quick Start

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Set up environment

```bash
cp .env.example .env
# Edit .env — set SECRET_KEY at minimum
```

### 3. Migrate & seed

```bash
python manage.py migrate
python manage.py loaddata core/fixtures/initial_data.json
```

### 4. Create admin user

```bash
python manage.py createsuperuser
```

### 5. Run

```bash
python manage.py runserver
```

Visit: http://127.0.0.1:8000  
Admin: http://127.0.0.1:8000/admin/

---

## 🎛️ What You Can Edit via Admin

Everything. Literally everything on the website is editable from `/admin/`:

| Section | What You Can Change |
|---|---|
| **Site Settings** | Company name, logo, tagline, favicon, hero text, stats, WhatsApp number, Facebook URL, Instagram URL, phone, address, footer text, SEO meta tags |
| **Products** | Add/remove/reorder products, change emoji, price, description, badge (Fresh/Sale/New), active/inactive |
| **Categories** | Add product categories shown as filter tabs |
| **Features** | "Why Us" section cards — icon, title, text |
| **How Steps** | Step-by-step process section |
| **Testimonials** | Customer reviews — stars, text, author, location |
| **Footer Links** | Links in Quick Links / Products / Contact columns |

### Uploading a Logo

1. Go to Admin → Site Settings
2. Upload a PNG or SVG logo (transparent background recommended)
3. It appears automatically in the navbar and footer

### Changing WhatsApp Number

1. Admin → Site Settings → Contact & Social
2. Update "WhatsApp number" (include country code, no + or spaces)
3. All WhatsApp buttons across the site update instantly

---

## 🌐 API

Products are also available as JSON for the frontend filter:

```
GET /api/products/                   → all products
GET /api/products/?category=tropical → filtered
```

---

## 🚢 Production Deployment

```bash
DEBUG=False
SECRET_KEY=<strong-random-key>
ALLOWED_HOSTS=yourdomain.com,www.yourdomain.com

python manage.py collectstatic
```

Use **Gunicorn** + **Nginx** for serving. WhiteNoise handles static files automatically.
