# BP-Agro-Botanist / api / app.py
# ─────────────────────────────────────────────────────────────
# Service : BP Agro Botanist
# Port    : 5002
# Purpose : Botanist dashboard API — zone readings, alert history,
#           field interventions, planting dates, optimal conditions,
#           rain event history and suppressed alert research.
#
# Routes  : /api/botanist/...   — dashboard data
#           /api/weather/...    — rain integration
# ─────────────────────────────────────────────────────────────

import os
import logging
from datetime import datetime, timedelta
from collections import defaultdict

from flask import Flask, request, jsonify
from flask_cors import CORS
import mysql.connector
from mysql.connector import pooling
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s'
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app, origins=os.getenv('CORS_ORIGINS', '*').split(','))


# ── DB Pool ───────────────────────────────────────────────────
_pool = None

def get_pool():
    global _pool
    if _pool is None:
        _pool = pooling.MySQLConnectionPool(
            pool_name='botanist_pool',
            pool_size=int(os.getenv('DB_POOL_SIZE', '5')),
            host=os.getenv('AURORA_HOST'),
            port=int(os.getenv('AURORA_PORT', '3306')),
            user=os.getenv('AURORA_USER'),
            password=os.getenv('AURORA_PASSWORD'),
            database=os.getenv('AURORA_DATABASE', 'soilmonitornig'),
            charset='utf8mb4',
            autocommit=True,
            connection_timeout=10,
        )
        logger.info("Botanist DB pool created")
    return _pool

def get_conn():
    return get_pool().get_connection()


# ═════════════════════════════════════════════════════════════
# SECTION A — BOTANIST DASHBOARD  /api/botanist
# ═════════════════════════════════════════════════════════════

@app.route('/api/botanist/health')
def botanist_health():
    try:
        conn = get_conn(); cur = conn.cursor()
        cur.execute("SELECT 1"); cur.fetchone(); cur.close(); conn.close()
        return jsonify({'status': 'ok', 'service': 'BP-Agro-Botanist',
                        'db': 'connected', 'ts': datetime.utcnow().isoformat()})
    except Exception as e:
        return jsonify({'status': 'degraded', 'db': 'disconnected', 'error': str(e)}), 503


@app.route('/api/botanist/farms')
def botanist_list_farms():
    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT f.farm_id, f.client_id,
                   f.farm_length, f.farm_width, f.created_at,
                   COUNT(DISTINCT s.machine_id) AS sensor_count,
                   COUNT(DISTINCT z.zone_code)  AS zone_count
            FROM farms f
            LEFT JOIN zones   z ON z.farm_id = f.farm_id
            LEFT JOIN sensors s ON s.farm_id = f.farm_id AND s.is_active = 1
            GROUP BY f.farm_id ORDER BY f.farm_id
        """)
        farms = cur.fetchall(); cur.close()
        for f in farms:
            if f.get('created_at'): f['created_at'] = f['created_at'].isoformat()
        return jsonify({'farms': farms})
    except Exception as e:
        logger.error(f"botanist_list_farms: {e}"); return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/botanist/farms/<farm_id>/zones')
def botanist_get_zones(farm_id):
    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT zone_code, crop,
                   CAST(x_axis AS UNSIGNED) AS x,
                   CAST(y_axis AS UNSIGNED) AS y
            FROM zones WHERE farm_id = %s ORDER BY y, x
        """, (farm_id,))
        zones = cur.fetchall(); cur.close()
        return jsonify({'zones': zones})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/botanist/farms/<farm_id>/alerts')
def botanist_get_alerts(farm_id):
    """
    Alert event counts per zone and parameter for a date range.

    Query params:
        date_from      ISO date string (default: 7 days ago)
        date_to        ISO date string (default: today)
        param          parameter name filter (optional)
        zone_code      single-zone filter (optional)
        zone_code_from start of zone range, inclusive (e.g. Z0001)
        zone_code_to   end of zone range, inclusive  (e.g. Z0250)

    Zone range filter (zone_code_from + zone_code_to):
        Designed for 2,500+ node farms where loading all zones at once
        is expensive. The botanist can request one quadrant at a time:
            ?zone_code_from=Z0001&zone_code_to=Z0625   (NW quadrant)
            ?zone_code_from=Z0626&zone_code_to=Z1250   (NE quadrant)
        Ranges are compared as strings using MySQL BETWEEN, which works
        correctly for zero-padded codes (Z0001 … Z9999).

        Priority: zone_code (exact) > zone_code_from+to (range) > all zones.
    """
    date_from_str  = request.args.get('date_from')
    date_to_str    = request.args.get('date_to')
    param_filter   = request.args.get('param')
    zone_filter    = request.args.get('zone_code')         # single zone
    zone_from      = request.args.get('zone_code_from')    # range start  FIX 4
    zone_to        = request.args.get('zone_code_to')      # range end    FIX 4

    date_to   = datetime.utcnow().replace(hour=23, minute=59, second=59)
    date_from = date_to - timedelta(days=7)
    if date_from_str:
        try: date_from = datetime.fromisoformat(date_from_str)
        except ValueError: return jsonify({'error': 'Invalid date_from'}), 400
    if date_to_str:
        try: date_to = datetime.fromisoformat(date_to_str).replace(hour=23, minute=59, second=59)
        except ValueError: return jsonify({'error': 'Invalid date_to'}), 400

    # Validate range params together
    if (zone_from and not zone_to) or (zone_to and not zone_from):
        return jsonify({'error': 'Provide both zone_code_from and zone_code_to'}), 400

    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)

        # Build zone WHERE clause based on filter type
        if zone_filter:
            zone_clause = "AND s.zone_code = %s"
            zone_params = [zone_filter]
        elif zone_from and zone_to:
            zone_clause = "AND s.zone_code BETWEEN %s AND %s"
            zone_params = [zone_from, zone_to]
        else:
            zone_clause = ""
            zone_params = []

        cur.execute(f"""
            SELECT s.machine_id, s.zone_code, z.crop
            FROM sensors s
            JOIN zones z ON z.farm_id = s.farm_id AND z.zone_code = s.zone_code
            WHERE s.farm_id = %s AND s.is_active = 1 {zone_clause}
        """, [farm_id] + zone_params)
        sensors = cur.fetchall()
        machine_ids = [s['machine_id'] for s in sensors]
        if not machine_ids:
            cur.close()
            return jsonify({'zone_param_counts': {}, 'zone_totals': {},
                            'param_totals': {}, 'total_alerts': 0,
                            'trend_buckets': [0]*8, 'bucket_labels': [],
                            'zone_range': {'from': zone_from, 'to': zone_to},
                            'zones_queried': 0})

        crops = list({s['crop'] for s in sensors if s['crop']})
        fmt   = ','.join(['%s']*len(crops))
        cur.execute(f"SELECT * FROM optimal_conditions WHERE crop IN ({fmt})", crops)
        optimal_map = {row['crop'].lower(): row for row in cur.fetchall()}

        fmt_ids = ','.join(['%s']*len(machine_ids))
        cur.execute(f"""
            SELECT machine_id, timestamp,
                   moisture, temperature, ec, ph,
                   n AS nitrogen, p AS phosphorus, k AS potassium
            FROM soildata
            WHERE machine_id IN ({fmt_ids})
              AND timestamp BETWEEN %s AND %s
            ORDER BY machine_id, timestamp
        """, machine_ids + [date_from, date_to])
        readings = cur.fetchall(); cur.close()
    except Exception as e:
        logger.error(f"botanist_get_alerts DB {farm_id}: {e}")
        return jsonify({'error': str(e)}), 500
    finally: conn.close()

    readings_by_machine = defaultdict(list)
    for r in readings: readings_by_machine[r['machine_id']].append(r)

    PARAMS = ['moisture','temperature','ph','ec','nitrogen','phosphorus','potassium']
    PARAM_KEYS = {
        'moisture':   ('soil_moisture_min','soil_moisture_max'),
        'temperature':('temperature_min','temperature_max'),
        'ph':         ('ph_min','ph_max'),
        'ec':         ('ec_min','ec_max'),
        'nitrogen':   ('nitrogen_min','nitrogen_max'),
        'phosphorus': ('phosphorus_min','phosphorus_max'),
        'potassium':  ('potassium_min','potassium_max'),
    }

    zone_param_counts = defaultdict(lambda: defaultdict(lambda: {'total':0,'high':0,'low':0}))
    zone_totals  = defaultdict(int)
    param_totals = defaultdict(int)
    total_alerts = 0
    span_ms      = max((date_to - date_from).total_seconds(), 1)
    trend_buckets = [0] * 8

    for sensor in sensors:
        mid  = sensor['machine_id']
        zone = sensor['zone_code']
        opt  = optimal_map.get((sensor['crop'] or '').lower())
        if not opt: continue
        rds = readings_by_machine.get(mid, [])
        if len(rds) < 6: continue
        for r in rds:
            for param in PARAMS:
                if param_filter and param != param_filter: continue
                val = r.get(param)
                if val is None: continue
                min_k, max_k = PARAM_KEYS[param]
                pmin, pmax = opt.get(min_k), opt.get(max_k)
                if pmin is None or pmax is None: continue
                if float(val) < float(pmin): direction = 'low'
                elif float(val) > float(pmax): direction = 'high'
                else: continue
                zone_param_counts[zone][param]['total']   += 1
                zone_param_counts[zone][param][direction] += 1
                zone_totals[zone] += 1; param_totals[param] += 1; total_alerts += 1
                elapsed = (r['timestamp'] - date_from).total_seconds()
                bucket  = min(7, int((elapsed / span_ms) * 8))
                trend_buckets[bucket] += 1

    days = (date_to - date_from).days
    if days <= 7:    labels = ['Mo','Tu','We','Th','Fr','Sa','Su','Su'][:8]
    elif days <= 31: labels = [f'W{i+1}' for i in range(8)]
    else:            labels = [f'P{i+1}' for i in range(8)]

    return jsonify({
        'zone_param_counts': {z: dict(p) for z, p in zone_param_counts.items()},
        'zone_totals':       dict(zone_totals),
        'param_totals':      dict(param_totals),
        'total_alerts':      total_alerts,
        'trend_buckets':     trend_buckets,
        'bucket_labels':     labels,
        'zone_range':        {'from': zone_from, 'to': zone_to},
        'zones_queried':     len(sensors),
    })


@app.route('/api/botanist/farms/<farm_id>/readings')
def botanist_get_readings(farm_id):
    date_from_str = request.args.get('date_from')
    date_to_str   = request.args.get('date_to')
    zone_filter   = request.args.get('zone_code')
    date_to   = datetime.utcnow()
    date_from = date_to - timedelta(days=90)
    if date_from_str:
        try: date_from = datetime.fromisoformat(date_from_str)
        except ValueError: return jsonify({'error': 'Invalid date_from'}), 400
    if date_to_str:
        try: date_to = datetime.fromisoformat(date_to_str)
        except ValueError: return jsonify({'error': 'Invalid date_to'}), 400

    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        zone_clause = "AND s.zone_code = %s" if zone_filter else ""
        params = [farm_id]
        if zone_filter: params.append(zone_filter)
        params += [date_from, date_to]
        cur.execute(f"""
            SELECT s.zone_code, DATE(sd.timestamp) AS day,
                   AVG(sd.moisture) AS moisture, AVG(sd.temperature) AS temperature,
                   AVG(sd.ec) AS ec, AVG(sd.ph) AS ph,
                   AVG(sd.n) AS nitrogen, AVG(sd.p) AS phosphorus, AVG(sd.k) AS potassium
            FROM soildata sd
            JOIN sensors s ON sd.machine_id = s.machine_id
            WHERE s.farm_id = %s {zone_clause}
              AND sd.timestamp BETWEEN %s AND %s
            GROUP BY s.zone_code, DATE(sd.timestamp)
            ORDER BY s.zone_code, day
        """, params)
        rows = cur.fetchall(); cur.close()
        by_zone = defaultdict(list)
        for r in rows:
            r['day'] = r['day'].isoformat() if hasattr(r['day'],'isoformat') else str(r['day'])
            by_zone[r['zone_code']].append(r)
        return jsonify({'readings_by_zone': dict(by_zone)})
    except Exception as e:
        logger.error(f"botanist_get_readings {farm_id}: {e}"); return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/botanist/farms/<farm_id>/interventions', methods=['GET'])
def botanist_list_interventions(farm_id):
    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT id, farm_id, zone_code, zone_from, zone_to,
                   entry_date, entry_type, title, notes, params,
                   followup_days, outcome, created_at
            FROM botanist_interventions WHERE farm_id = %s ORDER BY entry_date DESC
        """, (farm_id,))
        rows = cur.fetchall(); cur.close()
        for r in rows:
            r['params'] = r['params'].split(',') if r['params'] else []
            if r['entry_date']: r['entry_date'] = r['entry_date'].isoformat()
            if r['created_at']: r['created_at'] = r['created_at'].isoformat()
            # Expose range fields — null when intervention is for a single zone
            r['zone_from'] = r.get('zone_from')
            r['zone_to']   = r.get('zone_to')
        return jsonify({'interventions': rows})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/botanist/farms/<farm_id>/interventions', methods=['POST'])
def botanist_add_intervention(farm_id):
    """
    Add a field note or intervention.

    Fix 5 (v2.1): Added zone_from / zone_to range fields for batch
    interventions on large farms (2,500+ nodes). Either provide:

      Single zone:   { "zone_code": "Z0042", ... }
      Zone range:    { "zone_code": "BATCH", "zone_from": "Z0001",
                       "zone_to": "Z0625", ... }

    When zone_from + zone_to are provided they are stored alongside
    zone_code. The botanist dashboard can then display the range in
    the intervention log (e.g. "NW quadrant Z0001–Z0625").

    Required fields: entry_date, entry_type, title
    Conditionally required: zone_code OR (zone_from AND zone_to)
    """
    data = request.get_json()

    # Validate required fields
    for f in ['entry_date', 'entry_type', 'title']:
        if not data.get(f):
            return jsonify({'error': f'Missing field: {f}'}), 400

    zone_code = data.get('zone_code', '').strip()
    zone_from = data.get('zone_from', '').strip()
    zone_to   = data.get('zone_to',   '').strip()

    # Must provide either a single zone_code or a full range
    if not zone_code and not (zone_from and zone_to):
        return jsonify({
            'error': 'Provide zone_code for a single zone, '
                     'or both zone_from and zone_to for a batch intervention.'
        }), 400

    # If range provided without explicit zone_code, set a sentinel
    if not zone_code and zone_from and zone_to:
        zone_code = 'BATCH'

    # Validate range consistency (zone_from must sort <= zone_to)
    if zone_from and zone_to and zone_from > zone_to:
        return jsonify({'error': 'zone_from must be <= zone_to'}), 400

    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO botanist_interventions
                (farm_id, zone_code, zone_from, zone_to,
                 entry_date, entry_type, title, notes, params,
                 followup_days, outcome)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            farm_id,
            zone_code,
            zone_from or None,
            zone_to   or None,
            data['entry_date'],
            data['entry_type'],
            data['title'],
            data.get('notes', ''),
            ','.join(data.get('params', [])),
            data.get('followup_days'),
            data.get('outcome'),
        ))
        new_id = cur.lastrowid; conn.commit(); cur.close()
        return jsonify({
            'success':   True,
            'id':        new_id,
            'zone_code': zone_code,
            'zone_from': zone_from or None,
            'zone_to':   zone_to   or None,
        }), 201
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/botanist/farms/<farm_id>/interventions/<int:entry_id>', methods=['DELETE'])
def botanist_delete_intervention(farm_id, entry_id):
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM botanist_interventions WHERE id=%s AND farm_id=%s", (entry_id, farm_id))
        conn.commit()
        if cur.rowcount == 0: return jsonify({'error': 'Not found'}), 404
        cur.close(); return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/botanist/farms/<farm_id>/interventions/<int:entry_id>', methods=['PATCH'])
def botanist_update_intervention(farm_id, entry_id):
    data    = request.get_json()
    outcome = data.get('outcome')
    if outcome not in ('improved','unchanged','worsened',None):
        return jsonify({'error': 'Invalid outcome'}), 400
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE botanist_interventions SET outcome=%s WHERE id=%s AND farm_id=%s",
                    (outcome, entry_id, farm_id))
        conn.commit(); cur.close(); return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/botanist/farms/<farm_id>/planting', methods=['GET'])
def botanist_get_planting(farm_id):
    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT zone_code, planting_date FROM botanist_planting_dates WHERE farm_id=%s", (farm_id,))
        rows = cur.fetchall(); cur.close()
        result = {r['zone_code']: r['planting_date'].isoformat() for r in rows if r['planting_date']}
        return jsonify({'planting_dates': result})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/botanist/farms/<farm_id>/planting', methods=['POST'])
def botanist_save_planting(farm_id):
    data = request.get_json()
    if not data.get('zone_code') or not data.get('planting_date'):
        return jsonify({'error': 'Missing zone_code or planting_date'}), 400
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO botanist_planting_dates (farm_id, zone_code, planting_date)
            VALUES (%s,%s,%s) ON DUPLICATE KEY UPDATE planting_date=%s
        """, (farm_id, data['zone_code'], data['planting_date'], data['planting_date']))
        conn.commit(); cur.close(); return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/botanist/optimal')
def botanist_list_optimal():
    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT * FROM optimal_conditions ORDER BY crop")
        rows = cur.fetchall(); cur.close()
        return jsonify({'optimal_conditions': rows})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


# ═════════════════════════════════════════════════════════════
# SECTION B — RAIN INTEGRATION  /api/weather
# ═════════════════════════════════════════════════════════════

@app.route('/api/weather/farms/<farm_id>/rain-events')
def rain_list_events(farm_id):
    date_from = request.args.get('date_from',
        (datetime.utcnow() - timedelta(days=90)).strftime('%Y-%m-%d'))
    date_to = request.args.get('date_to', datetime.utcnow().strftime('%Y-%m-%d'))
    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT id, farm_id, started_at, ended_at, tier_peak, tier_current,
                   precip_total_mm, auto_resumed, recovery_end_at, event_duration_min,
                   CASE WHEN ended_at IS NULL THEN TRUE ELSE FALSE END AS is_active
            FROM rain_events
            WHERE farm_id = %s
              AND started_at >= %s AND started_at <= DATE_ADD(%s, INTERVAL 1 DAY)
            ORDER BY started_at DESC
        """, (farm_id, date_from, date_to))
        rows = cur.fetchall(); cur.close()
        for r in rows:
            for k in ('started_at','ended_at','recovery_end_at'):
                if r.get(k): r[k] = r[k].isoformat()
            r['is_active'] = bool(r['is_active']); r['auto_resumed'] = bool(r['auto_resumed'])
        return jsonify({'rain_events': rows})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/weather/farms/<farm_id>/rain-events/active')
def rain_active_event(farm_id):
    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT id, farm_id, started_at, tier_peak, tier_current, precip_total_mm,
                   recovery_end_at,
                   TIMESTAMPDIFF(MINUTE, started_at, UTC_TIMESTAMP()) AS duration_min
            FROM rain_events
            WHERE farm_id = %s AND ended_at IS NULL
            ORDER BY started_at DESC LIMIT 1
        """, (farm_id,))
        row = cur.fetchone(); cur.close()
        if not row: return jsonify({'active_event': None})
        for k in ('started_at','recovery_end_at'):
            if row.get(k): row[k] = row[k].isoformat()
        return jsonify({'active_event': row})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/weather/farms/<farm_id>/rain-events/summary')
def rain_summary(farm_id):
    date_from = request.args.get('date_from',
        (datetime.utcnow() - timedelta(days=90)).strftime('%Y-%m-%d'))
    date_to = request.args.get('date_to', datetime.utcnow().strftime('%Y-%m-%d'))
    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT COUNT(*) AS total_events,
                   SUM(event_duration_min) AS total_rain_minutes,
                   AVG(tier_peak) AS avg_peak_tier,
                   SUM(precip_total_mm) AS total_precip_mm,
                   SUM(CASE WHEN tier_peak=1 THEN 1 ELSE 0 END) AS tier1_events,
                   SUM(CASE WHEN tier_peak=2 THEN 1 ELSE 0 END) AS tier2_events,
                   SUM(CASE WHEN tier_peak=3 THEN 1 ELSE 0 END) AS tier3_events,
                   SUM(CASE WHEN auto_resumed THEN 1 ELSE 0 END) AS auto_resumed_count
            FROM rain_events
            WHERE farm_id=%s AND started_at>=%s
              AND started_at<=DATE_ADD(%s,INTERVAL 1 DAY) AND ended_at IS NOT NULL
        """, (farm_id, date_from, date_to))
        summary = cur.fetchone()
        cur.execute("""
            SELECT COUNT(*) AS suppressed_alerts
            FROM alert_suppression_log asl
            JOIN rain_events re ON re.id = asl.rain_event_id
            WHERE asl.farm_id=%s AND asl.suppressed_at>=%s
              AND asl.suppressed_at<=DATE_ADD(%s,INTERVAL 1 DAY)
        """, (farm_id, date_from, date_to))
        suppressed = cur.fetchone(); cur.close()
        summary['suppressed_alerts'] = suppressed['suppressed_alerts'] if suppressed else 0
        for k, v in summary.items():
            if v is not None and hasattr(v,'__float__'): summary[k] = float(v)
        return jsonify({'summary': summary, 'date_from': date_from, 'date_to': date_to})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


@app.route('/api/weather/farms/<farm_id>/rain-events/<int:event_id>/suppressed-alerts')
def rain_suppressed_alerts(farm_id, event_id):
    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("""
            SELECT id, zone_code, machine_id, suppressed_at,
                   alert_param, alert_value, alert_threshold, rain_tier
            FROM alert_suppression_log
            WHERE farm_id=%s AND rain_event_id=%s ORDER BY suppressed_at ASC
        """, (farm_id, event_id))
        rows = cur.fetchall(); cur.close()
        for r in rows:
            if r.get('suppressed_at'): r['suppressed_at'] = r['suppressed_at'].isoformat()
            if r.get('alert_value')   is not None: r['alert_value']   = float(r['alert_value'])
            if r.get('alert_threshold') is not None: r['alert_threshold'] = float(r['alert_threshold'])
        return jsonify({'suppressed_alerts': rows, 'event_id': event_id})
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    finally: conn.close()


# ── Entry point ───────────────────────────────────────────────
if __name__ == '__main__':
    port  = int(os.getenv('PORT', 5002))
    debug = os.getenv('FLASK_ENV', 'production') == 'development'
    logger.info(f"BP-Agro-Botanist starting on port {port}")
    app.run(host='0.0.0.0', port=port, debug=debug)
