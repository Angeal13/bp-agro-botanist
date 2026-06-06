# bp-agro-botanist

**BP Agro — Botanist Dashboard**

Soil health analytics dashboard for agronomists and botanists. Single-page application with a Flask API backend connected to Aurora. Shows farm-level and zone-level readings, heatmaps, sparklines, crop rotation history, and alert summaries.

## Features
- Multi-farm / multi-client overview with KPI cards
- Zone heatmap with 7-parameter overlay
- 30-day sparklines per zone
- Crop rotation history per zone
- Alert type breakdown and severity timeline
- Weather widget

## Quick Start
```bash
git clone https://github.com/bp-agro/bp-agro-botanist
cd bp-agro-botanist
cp .env.example .env
nano .env
bash deploy.sh
```

## Environment Variables
```
DB_HOST=your-aurora-cluster.rds.amazonaws.com
DB_USER=bpagro
DB_PASSWORD=FILL_ME
DB_NAME=soildb
PORT=5002
FLASK_ENV=production
```

## Frontend Configuration
The frontend reads `window.BP_AGRO_API` for the API base URL. Set this before
the script tag, or leave it unset to default to `http://localhost:5002`:
```html
<script>window.BP_AGRO_API = 'https://your-domain.com';</script>
```

## API Endpoints (Botanist Read-Only)
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | /api/botanist/farms | All farms with zone + sensor counts |
| GET | /api/botanist/farms/{id}/zones | Zone list with crop and coordinates |
| GET | /api/botanist/farms/{id}/alerts | Alert history (filterable by date) |
| GET | /api/botanist/farms/{id}/readings | Latest soil readings per zone |

## Repository Structure
```
api/
  app.py              — Flask API, all /api/botanist/* endpoints
frontend/
  index.html          — Single-page dashboard (vanilla JS, no build step)
database/
  aws_schema.sql      — Aurora schema
  migrate_v2_1.sql    — v2.1 migration
services/
  bpagro-botanist.service — systemd unit
```
