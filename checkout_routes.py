from flask import Blueprint, request, jsonify
from datetime import datetime
import psycopg2
from psycopg2.extras import RealDictCursor

checkout_bp = Blueprint('checkout', __name__)

DB_CONFIG = {
    'host': 'localhost',
    'database': 'tool_tracking',
    'user': 'postgres',
    'password': 'Edgeh2005',  
    'port': 5432
}

def to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0

def to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0

def get_db():
    """Get database connection"""
    conn = psycopg2.connect(**DB_CONFIG)
    return conn

def get_employee_from_session(session_id):
    """Get employee details from session"""
    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    cur.execute('''
        SELECT e.employee_id, e.name, e.role, e.department
        FROM sessions s
        JOIN employees e ON s.employee_id = e.employee_id
        WHERE s.session_id = %s AND s.logout_time IS NULL
    ''', (session_id,))
    
    employee = cur.fetchone()
    cur.close()
    conn.close()
    
    return employee

def calculate_health_score(actual_hours, estimated_hours):
    """Calculate health score based on usage percentage"""
    if estimated_hours == 0:
        return 100
    
    usage_percent = (actual_hours / estimated_hours) * 100
    
    # Green: 0-70%, Yellow: 70-90%, Red: 90%+
    if usage_percent < 70:
        health_score = int(100 - usage_percent)
        alert = 'Green'
    elif usage_percent < 90:
        health_score = int(100 - usage_percent)
        alert = 'Yellow'
    else:
        health_score = max(0, int(100 - usage_percent))
        alert = 'Red'
    
    return health_score, alert

@checkout_bp.route('/checkout', methods=['POST'])
def checkout_tool():
    """
    Checkout tool to logged-in user
    
    Request body:
    {
        "session_id": "abc123...",
        "barcode": "TOOL001"
    }
    
    Returns:
    {
        "success": true,
        "message": "Tool checked out successfully",
        "checkout_info": {
            "tool_name": "...",
            "employee_name": "...",
            "checkout_time": "..."
        }
    }
    """
    try:
        data = request.json
        session_id = data.get('session_id')
        barcode = data.get('barcode')
        
        if not session_id or not barcode:
            return jsonify({'error': 'Session ID and barcode required'}), 400
        
        # Get employee from session
        employee = get_employee_from_session(session_id)
        if not employee:
            return jsonify({'error': 'Invalid or expired session'}), 401
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Check if tool exists
        cur.execute('SELECT * FROM tools WHERE barcode = %s', (barcode,))
        tool = cur.fetchone()
        
        if not tool:
            return jsonify({'error': 'Tool not found'}), 404
        
        # Check if tool is already checked out
        cur.execute('''
            SELECT * FROM checkout_history
            WHERE tool_barcode = %s AND checkin_time IS NULL
        ''', (barcode,))
        
        existing_checkout = cur.fetchone()
        
        if existing_checkout:
            return jsonify({
                'error': f'Tool is already checked out to {existing_checkout["employee_id"]} since {existing_checkout["checkout_time"]}'
            }), 400
        
        # Create checkout record
        checkout_time = datetime.now()
        
        cur.execute('''
            INSERT INTO checkout_history (
                tool_barcode, employee_id, checkout_time, checkout_rack
            ) VALUES (%s, %s, %s, %s)
            RETURNING id
        ''', (barcode, employee['employee_id'], checkout_time, tool['assigned_rack']))
        
        checkout_id = cur.fetchone()['id']
        
        # Update tool status
        cur.execute('''
            UPDATE tools SET status = 'in-use' WHERE barcode = %s
        ''', (barcode,))
        
        # Log the action
        cur.execute('''
            INSERT INTO tool_logs (tool_barcode, action, employee_id, details)
            VALUES (%s, %s, %s, %s)
        ''', (
            barcode,
            'CHECKOUT',
            employee['employee_id'],
            f"Checked out by {employee['name']} ({employee['role']})"
        ))
        
        conn.commit()
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'message': f'Tool checked out successfully to {employee["name"]}',
            'checkout_info': {
                'checkout_id': checkout_id,
                'tool_name': tool['tool_name'],
                'tool_barcode': barcode,
                'employee_id': employee['employee_id'],
                'employee_name': employee['name'],
                'checkout_time': checkout_time.strftime('%Y-%m-%d %H:%M:%S'),
                'checkout_rack': tool['assigned_rack']
            }
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@checkout_bp.route('/checkin', methods=['POST'])
def checkin_tool():
    """
    Checkin tool with rack validation
    
    Request body:
    {
        "session_id": "abc123...",
        "tool_barcode": "TOOL001",
        "rack_barcode": "RACK-A-01"  (optional, for validation)
    }
    
    Returns:
    {
        "success": true,
        "message": "Tool checked in successfully",
        "rack_validation": {
            "correct_rack": "RACK-A-01",
            "scanned_rack": "RACK-A-01",
            "matches": true
        },
        "usage_info": {
            "duration_hours": 4.5,
            "new_actual_hours": 149.5,
            "new_health_score": 65,
            "alert_status": "Yellow"
        }
    }
    """
    try:
        data = request.json
        session_id = data.get('session_id')
        tool_barcode = data.get('tool_barcode')
        rack_barcode = data.get('rack_barcode')  # Optional
        
        if not session_id or not tool_barcode:
            return jsonify({'error': 'Session ID and tool barcode required'}), 400
        
        # Get employee from session
        employee = get_employee_from_session(session_id)
        if not employee:
            return jsonify({'error': 'Invalid or expired session'}), 401
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Get tool info
        cur.execute('SELECT * FROM tools WHERE barcode = %s', (tool_barcode,))
        tool = cur.fetchone()
        
        if not tool:
            return jsonify({'error': 'Tool not found'}), 404
        
        # Get active checkout
        cur.execute('''
            SELECT * FROM checkout_history
            WHERE tool_barcode = %s AND checkin_time IS NULL
            ORDER BY checkout_time DESC LIMIT 1
        ''', (tool_barcode,))
        
        checkout = cur.fetchone()
        
        if not checkout:
            return jsonify({'error': 'Tool is not currently checked out'}), 400
        
        # Calculate duration
        checkin_time = datetime.now()
        checkout_time = checkout['checkout_time']
        duration = checkin_time - checkout_time
        duration_hours = round(duration.total_seconds() / 3600, 2)
        
        # Rack validation
        correct_rack = tool['assigned_rack']
        rack_validation = {
            'correct_rack': correct_rack,
            'scanned_rack': rack_barcode,
            'matches': rack_barcode == correct_rack if rack_barcode else None,
            'message': None
        }
        
        if rack_barcode:
            if rack_barcode != correct_rack:
                rack_validation['message'] = f"⚠️ This tool belongs in {correct_rack}, but you scanned {rack_barcode}. Please place in correct location."
            else:
                rack_validation['message'] = f"✓ Correct! Tool placed in {correct_rack}"
        else:
            rack_validation['message'] = f"Note: This tool should be placed in {correct_rack}"
        
        # Update actual hours
        new_actual_hours = round(float(tool['actual_hours']) + duration_hours, 2)
        
        # Calculate new health score
        new_health_score, new_alert = calculate_health_score(
            new_actual_hours,
            float(tool['estimated_hours'])
        )
        
        # Update checkout record
        cur.execute('''
            UPDATE checkout_history
            SET checkin_time = %s,
                checkin_rack = %s,
                duration_hours = %s
            WHERE id = %s
        ''', (checkin_time, rack_barcode or correct_rack, duration_hours, checkout['id']))
        
        # Update tool
        cur.execute('''
            UPDATE tools
            SET status = 'available',
                actual_hours = %s,
                health_score = %s,
                tip_wear_alert = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE barcode = %s
        ''', (new_actual_hours, new_health_score, new_alert, tool_barcode))
        
        # Log the action
        cur.execute('''
            INSERT INTO tool_logs (tool_barcode, action, employee_id, details)
            VALUES (%s, %s, %s, %s)
        ''', (
            tool_barcode,
            'CHECKIN',
            employee['employee_id'],
            f"Checked in by {employee['name']} after {duration_hours}h use"
        ))
        
        conn.commit()
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'message': 'Tool checked in successfully',
            'rack_validation': rack_validation,
            'usage_info': {
                'duration_hours': duration_hours,
                'previous_hours': float(tool['actual_hours']),
                'new_actual_hours': new_actual_hours,
                'estimated_hours': float(tool['estimated_hours']),
                'usage_percentage': round((new_actual_hours / float(tool['estimated_hours'])) * 100, 1),
                'new_health_score': new_health_score,
                'alert_status': new_alert,
                'previous_alert': tool['tip_wear_alert']
            },
            'checkout_info': {
                'checked_out_by': checkout['employee_id'],
                'checkout_time': checkout['checkout_time'].strftime('%Y-%m-%d %H:%M:%S'),
                'checked_in_by': employee['employee_id'],
                'checkin_time': checkin_time.strftime('%Y-%m-%d %H:%M:%S')
            }
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@checkout_bp.route('/status/<barcode>', methods=['GET'])
def get_tool_status(barcode):
    """
    Get current checkout status of a tool
    
    Returns:
    {
        "success": true,
        "tool": {...},
        "status": "available" | "in-use",
        "checkout_info": {...} or null
    }
    """
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Get tool
        cur.execute('SELECT * FROM tools WHERE barcode = %s', (barcode,))
        tool = cur.fetchone()
        
        if not tool:
            return jsonify({'error': 'Tool not found'}), 404
        
        # Check if checked out
        cur.execute('''
            SELECT ch.*, e.name as employee_name, e.department
            FROM checkout_history ch
            JOIN employees e ON ch.employee_id = e.employee_id
            WHERE ch.tool_barcode = %s AND ch.checkin_time IS NULL
            ORDER BY ch.checkout_time DESC LIMIT 1
        ''', (barcode,))
        
        checkout = cur.fetchone()
        
        cur.close()
        conn.close()
        
        if checkout:
            # Calculate current duration
            now = datetime.now()
            duration = now - checkout['checkout_time']
            duration_hours = round(duration.total_seconds() / 3600, 2)
            
            return jsonify({
                'success': True,
                'tool': dict(tool),
                'status': 'in-use',
                'checkout_info': {
                    'employee_id': checkout['employee_id'],
                    'employee_name': checkout['employee_name'],
                    'department': checkout['department'],
                    'checkout_time': checkout['checkout_time'].strftime('%Y-%m-%d %H:%M:%S'),
                    'duration_hours': duration_hours,
                    'checkout_rack': checkout['checkout_rack']
                }
            })
        else:
            return jsonify({
                'success': True,
                'tool': dict(tool),
                'status': 'available',
                'checkout_info': None
            })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@checkout_bp.route('/my-checkouts', methods=['GET'])
def get_my_checkouts():
    """
    Get all active checkouts for logged-in user
    
    Query params:
    ?session_id=abc123...
    
    Returns list of tools currently checked out to this user
    """
    try:
        session_id = request.args.get('session_id')
        
        if not session_id:
            return jsonify({'error': 'Session ID required'}), 400
        
        # Get employee from session
        employee = get_employee_from_session(session_id)
        if not employee:
            return jsonify({'error': 'Invalid or expired session'}), 401
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Get all active checkouts for this user
        cur.execute('''
            SELECT 
                ch.*,
                t.tool_name,
                t.assigned_rack,
                t.health_score,
                t.tip_wear_alert
            FROM checkout_history ch
            JOIN tools t ON ch.tool_barcode = t.barcode
            WHERE ch.employee_id = %s AND ch.checkin_time IS NULL
            ORDER BY ch.checkout_time DESC
        ''', (employee['employee_id'],))
        
        checkouts = cur.fetchall()
        
        # Calculate current duration for each
        result = []
        for checkout in checkouts:
            now = datetime.now()
            duration = now - checkout['checkout_time']
            duration_hours = round(duration.total_seconds() / 3600, 2)
            
            result.append({
                'checkout_id': checkout['id'],
                'tool_barcode': checkout['tool_barcode'],
                'tool_name': checkout['tool_name'],
                'checkout_time': checkout['checkout_time'].strftime('%Y-%m-%d %H:%M:%S'),
                'duration_hours': duration_hours,
                'checkout_rack': checkout['checkout_rack'],
                'assigned_rack': checkout['assigned_rack'],
                'health_score': checkout['health_score'],
                'alert_status': checkout['tip_wear_alert']
            })
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'employee': {
                'employee_id': employee['employee_id'],
                'name': employee['name']
            },
            'count': len(result),
            'checkouts': result
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@checkout_bp.route('/all-checkouts', methods=['GET'])
def get_all_checkouts():
    """
    Get all active checkouts (Supervisor/Admin only)
    
    Query params:
    ?session_id=abc123...
    
    Returns list of all tools currently checked out
    """

    
    try:
        session_id = request.args.get('session_id')
        
        if not session_id:
            return jsonify({'error': 'Session ID required'}), 400
        
        # Get employee from session
        employee = get_employee_from_session(session_id)
        if not employee:
            return jsonify({'error': 'Invalid or expired session'}), 401
        
        # Check permission (Supervisor or Admin)
        if employee['role'] not in ['Supervisor', 'Admin']:
            return jsonify({'error': 'Permission denied. Supervisor or Admin required.'}), 403
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Get all active checkouts
        cur.execute('''
            SELECT 
                ch.*,
                t.tool_name,
                t.assigned_rack,
                t.health_score,
                t.tip_wear_alert,
                e.name as employee_name,
                e.department
            FROM checkout_history ch
            JOIN tools t ON ch.tool_barcode = t.barcode
            JOIN employees e ON ch.employee_id = e.employee_id
            WHERE ch.checkin_time IS NULL
            ORDER BY ch.checkout_time DESC
        ''')
        
        checkouts = cur.fetchall()
        
        # Calculate current duration for each
        result = []
        for checkout in checkouts:
            now = datetime.now()
            duration = now - checkout['checkout_time']
            duration_hours = round(duration.total_seconds() / 3600, 2)
            
            # Check if overdue (>24 hours)
            is_overdue = duration_hours > 24
            
            result.append({
                'checkout_id': checkout['id'],
                'tool_barcode': checkout['tool_barcode'],
                'tool_name': checkout['tool_name'],
                'employee_id': checkout['employee_id'],
                'employee_name': checkout['employee_name'],
                'department': checkout['department'],
                'checkout_time': checkout['checkout_time'].strftime('%Y-%m-%d %H:%M:%S'),
                'duration_hours': duration_hours,
                'is_overdue': is_overdue,
                'checkout_rack': checkout['checkout_rack'],
                'assigned_rack': checkout['assigned_rack'],
                'health_score': checkout['health_score'],
                'alert_status': checkout['tip_wear_alert']
            })
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'count': len(result),
            'checkouts': result
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@checkout_bp.route('/generate-qr', methods=['POST'])
def generate_qr():
    data = request.json

    barcode = data.get('barcode')
    url = data.get('url')

    if not barcode:
        return jsonify({'error': 'Barcode is required'}), 400

    # Frontend base URL
    BASE_URL = "http://localhost:3000/tool?barcode="

    if url:
        qr_data = url
    else:
        qr_data = f"{BASE_URL}{barcode}"


    import qrcode
    import base64
    from io import BytesIO

    qr_img = qrcode.make(qr_data)
    buffer = BytesIO()
    qr_img.save(buffer, format="PNG")
    buffer.seek(0)

    qr_base64 = base64.b64encode(buffer.getvalue()).decode()

    return jsonify({
        "success": True,
        "qr_data": qr_data,
        "qr_image_base64": f"data:image/png;base64,{qr_base64}"
    })
