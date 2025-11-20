from flask import Blueprint, request, jsonify, send_file
from datetime import datetime, timedelta
import psycopg2
from psycopg2.extras import RealDictCursor
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from io import BytesIO

logs_bp = Blueprint('logs', __name__)

DB_CONFIG = {
    'host': 'localhost',
    'database': 'tool_tracking',
    'user': 'postgres',
    'password': 'Edgeh2005',  
    'port': 5432
}

def get_db():
    """Get database connection"""
    conn = psycopg2.connect(**DB_CONFIG)
    return conn

def verify_session(session_id):
    """Verify session and return employee info"""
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

@logs_bp.route('/checkout-history', methods=['GET'])
def get_checkout_history():
    """
    Get checkout/checkin history with filters
    
    Query params:
    ?session_id=abc123...
    &start_date=2024-01-01  (optional)
    &end_date=2024-12-31    (optional)
    &employee_id=EMP001     (optional)
    &tool_barcode=TOOL001   (optional)
    &status=completed       (optional: completed, active)
    &limit=100              (optional, default 100)
    
    Returns paginated history
    """
    try:
        session_id = request.args.get('session_id')
        
        if not session_id:
            return jsonify({'error': 'Session ID required'}), 400
        
        # Verify session
        employee = verify_session(session_id)
        if not employee:
            return jsonify({'error': 'Invalid or expired session'}), 401
        
        # Check if Operator (can only see own history)
        if employee['role'] == 'Operator':
            employee_filter = employee['employee_id']
        else:
            employee_filter = request.args.get('employee_id')
        
        # Get filters
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        tool_barcode = request.args.get('tool_barcode')
        status = request.args.get('status')  # completed or active
        limit = int(request.args.get('limit', 100))
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Build query
        query = '''
            SELECT 
                ch.*,
                t.tool_name,
                t.assigned_rack,
                e.name as employee_name,
                e.department
            FROM checkout_history ch
            JOIN tools t ON ch.tool_barcode = t.barcode
            JOIN employees e ON ch.employee_id = e.employee_id
            WHERE 1=1
        '''
        params = []
        
        # Apply filters
        if employee_filter:
            query += ' AND ch.employee_id = %s'
            params.append(employee_filter)
        
        if start_date:
            query += ' AND ch.checkout_time >= %s'
            params.append(start_date)
        
        if end_date:
            # Add one day to include the entire end date
            end_datetime = datetime.strptime(end_date, '%Y-%m-%d') + timedelta(days=1)
            query += ' AND ch.checkout_time < %s'
            params.append(end_datetime)
        
        if tool_barcode:
            query += ' AND ch.tool_barcode = %s'
            params.append(tool_barcode)
        
        if status == 'completed':
            query += ' AND ch.checkin_time IS NOT NULL'
        elif status == 'active':
            query += ' AND ch.checkin_time IS NULL'
        
        query += ' ORDER BY ch.checkout_time DESC LIMIT %s'
        params.append(limit)
        
        cur.execute(query, params)
        history = cur.fetchall()
        
        # Format results
        result = []
        for record in history:
            item = {
                'checkout_id': record['id'],
                'tool_barcode': record['tool_barcode'],
                'tool_name': record['tool_name'],
                'employee_id': record['employee_id'],
                'employee_name': record['employee_name'],
                'department': record['department'],
                'checkout_time': record['checkout_time'].strftime('%Y-%m-%d %H:%M:%S'),
                'checkin_time': record['checkin_time'].strftime('%Y-%m-%d %H:%M:%S') if record['checkin_time'] else None,
                'duration_hours': float(record['duration_hours']) if record['duration_hours'] else None,
                'checkout_rack': record['checkout_rack'],
                'checkin_rack': record['checkin_rack'],
                'status': 'completed' if record['checkin_time'] else 'active'
            }
            
            # Calculate current duration for active checkouts
            if not record['checkin_time']:
                now = datetime.now()
                duration = now - record['checkout_time']
                item['duration_hours'] = round(duration.total_seconds() / 3600, 2)
                item['is_overdue'] = item['duration_hours'] > 24
            
            result.append(item)
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'count': len(result),
            'filters': {
                'employee_id': employee_filter,
                'start_date': start_date,
                'end_date': end_date,
                'tool_barcode': tool_barcode,
                'status': status
            },
            'history': result
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@logs_bp.route('/tool-logs', methods=['GET'])
def get_tool_logs():
    """
    Get tool activity logs
    
    Query params:
    ?session_id=abc123...
    &tool_barcode=TOOL001  (optional)
    &action=CHECKOUT       (optional: CHECKOUT, CHECKIN, TOOL_ADDED, TOOL_UPDATED, etc.)
    &start_date=2024-01-01 (optional)
    &limit=100             (optional)
    
    Returns activity logs
    """
    try:
        session_id = request.args.get('session_id')
        
        if not session_id:
            return jsonify({'error': 'Session ID required'}), 400
        
        # Verify session
        employee = verify_session(session_id)
        if not employee:
            return jsonify({'error': 'Invalid or expired session'}), 401
        
        # Only Supervisor/Admin can view logs
        if employee['role'] not in ['Supervisor', 'Admin']:
            return jsonify({'error': 'Permission denied. Supervisor or Admin required.'}), 403
        
        # Get filters
        tool_barcode = request.args.get('tool_barcode')
        action = request.args.get('action')
        start_date = request.args.get('start_date')
        limit = int(request.args.get('limit', 100))
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Build query
        query = '''
            SELECT 
                tl.*,
                e.name as employee_name,
                e.role as employee_role,
                t.tool_name
            FROM tool_logs tl
            LEFT JOIN employees e ON tl.employee_id = e.employee_id
            LEFT JOIN tools t ON tl.tool_barcode = t.barcode
            WHERE 1=1
        '''
        params = []
        
        if tool_barcode:
            query += ' AND tl.tool_barcode = %s'
            params.append(tool_barcode)
        
        if action:
            query += ' AND tl.action = %s'
            params.append(action)
        
        if start_date:
            query += ' AND tl.timestamp >= %s'
            params.append(start_date)
        
        query += ' ORDER BY tl.timestamp DESC LIMIT %s'
        params.append(limit)
        
        cur.execute(query, params)
        logs = cur.fetchall()
        
        result = []
        for log in logs:
            result.append({
                'log_id': log['id'],
                'tool_barcode': log['tool_barcode'],
                'tool_name': log['tool_name'],
                'action': log['action'],
                'employee_id': log['employee_id'],
                'employee_name': log['employee_name'],
                'employee_role': log['employee_role'],
                'details': log['details'],
                'timestamp': log['timestamp'].strftime('%Y-%m-%d %H:%M:%S')
            })
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'count': len(result),
            'filters': {
                'tool_barcode': tool_barcode,
                'action': action,
                'start_date': start_date
            },
            'logs': result
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@logs_bp.route('/export-excel', methods=['POST'])
def export_to_excel():
    """
    Export checkout history to Excel
    
    Request body:
    {
        "session_id": "abc123...",
        "start_date": "2024-01-01",  (optional)
        "end_date": "2024-12-31",    (optional)
        "employee_id": "EMP001",     (optional)
        "tool_barcode": "TOOL001"    (optional)
    }
    
    Returns Excel file (.xlsx)
    """
    try:
        data = request.json
        session_id = data.get('session_id')
        
        if not session_id:
            return jsonify({'error': 'Session ID required'}), 400
        
        # Verify session
        employee = verify_session(session_id)
        if not employee:
            return jsonify({'error': 'Invalid or expired session'}), 401
        
        # Only Supervisor/Admin can export
        if employee['role'] not in ['Supervisor', 'Admin']:
            return jsonify({'error': 'Permission denied. Supervisor or Admin required.'}), 403
        
        # Get filters
        start_date = data.get('start_date')
        end_date = data.get('end_date')
        employee_filter = data.get('employee_id')
        tool_barcode = data.get('tool_barcode')
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Build query (same as checkout-history but without limit)
        query = '''
            SELECT 
                ch.*,
                t.tool_name,
                t.company,
                t.insert_name,
                t.assigned_rack,
                e.name as employee_name,
                e.department
            FROM checkout_history ch
            JOIN tools t ON ch.tool_barcode = t.barcode
            JOIN employees e ON ch.employee_id = e.employee_id
            WHERE 1=1
        '''
        params = []
        
        if employee_filter:
            query += ' AND ch.employee_id = %s'
            params.append(employee_filter)
        
        if start_date:
            query += ' AND ch.checkout_time >= %s'
            params.append(start_date)
        
        if end_date:
            end_datetime = datetime.strptime(end_date, '%Y-%m-%d') + timedelta(days=1)
            query += ' AND ch.checkout_time < %s'
            params.append(end_datetime)
        
        if tool_barcode:
            query += ' AND ch.tool_barcode = %s'
            params.append(tool_barcode)
        
        query += ' ORDER BY ch.checkout_time DESC'
        
        cur.execute(query, params)
        history = cur.fetchall()
        
        cur.close()
        conn.close()
        
        # Create Excel workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Checkout History"
        
        # Define headers
        headers = [
            'Checkout ID',
            'Tool Barcode',
            'Tool Name',
            'Company',
            'Insert Name',
            'Employee ID',
            'Employee Name',
            'Department',
            'Checkout Time',
            'Checkin Time',
            'Duration (Hours)',
            'Checkout Rack',
            'Checkin Rack',
            'Status'
        ]
        
        # Style for headers
        header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)
        
        # Write headers
        for col, header in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=col)
            cell.value = header
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal='center', vertical='center')
        
        # Write data
        for row_idx, record in enumerate(history, start=2):
            ws.cell(row=row_idx, column=1, value=record['id'])
            ws.cell(row=row_idx, column=2, value=record['tool_barcode'])
            ws.cell(row=row_idx, column=3, value=record['tool_name'])
            ws.cell(row=row_idx, column=4, value=record['company'])
            ws.cell(row=row_idx, column=5, value=record['insert_name'])
            ws.cell(row=row_idx, column=6, value=record['employee_id'])
            ws.cell(row=row_idx, column=7, value=record['employee_name'])
            ws.cell(row=row_idx, column=8, value=record['department'])
            ws.cell(row=row_idx, column=9, value=record['checkout_time'].strftime('%Y-%m-%d %H:%M:%S'))
            ws.cell(row=row_idx, column=10, value=record['checkin_time'].strftime('%Y-%m-%d %H:%M:%S') if record['checkin_time'] else 'Active')
            ws.cell(row=row_idx, column=11, value=float(record['duration_hours']) if record['duration_hours'] else '')
            ws.cell(row=row_idx, column=12, value=record['checkout_rack'])
            ws.cell(row=row_idx, column=13, value=record['checkin_rack'])
            ws.cell(row=row_idx, column=14, value='Completed' if record['checkin_time'] else 'Active')
        
        # Auto-adjust column widths
        for column in ws.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            ws.column_dimensions[column_letter].width = adjusted_width
        
        # Save to BytesIO
        excel_file = BytesIO()
        wb.save(excel_file)
        excel_file.seek(0)
        
        # Generate filename
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f'Tool_Checkout_History_{timestamp}.xlsx'
        
        return send_file(
            excel_file,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@logs_bp.route('/statistics', methods=['GET'])
def get_statistics():
    """
    Get detailed statistics
    
    Query params:
    ?session_id=abc123...
    &start_date=2024-01-01 (optional)
    &end_date=2024-12-31   (optional)
    
    Returns comprehensive statistics
    """
    try:
        session_id = request.args.get('session_id')
        
        if not session_id:
            return jsonify({'error': 'Session ID required'}), 400
        
        # Verify session
        employee = verify_session(session_id)
        if not employee:
            return jsonify({'error': 'Invalid or expired session'}), 401
        
        # Only Supervisor/Admin can view stats
        if employee['role'] not in ['Supervisor', 'Admin']:
            return jsonify({'error': 'Permission denied. Supervisor or Admin required.'}), 403
        
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        date_filter = ''
        params = []
        
        if start_date:
            date_filter += ' AND checkout_time >= %s'
            params.append(start_date)
        
        if end_date:
            end_datetime = datetime.strptime(end_date, '%Y-%m-%d') + timedelta(days=1)
            date_filter += ' AND checkout_time < %s'
            params.append(end_datetime)
        
        # Total checkouts
        cur.execute(f'SELECT COUNT(*) as count FROM checkout_history WHERE 1=1 {date_filter}', params)
        total_checkouts = cur.fetchone()['count']
        
        # Completed checkouts
        cur.execute(f'SELECT COUNT(*) as count FROM checkout_history WHERE checkin_time IS NOT NULL {date_filter}', params)
        completed = cur.fetchone()['count']
        
        # Active checkouts
        cur.execute(f'SELECT COUNT(*) as count FROM checkout_history WHERE checkin_time IS NULL {date_filter}', params)
        active = cur.fetchone()['count']
        
        # Average duration
        cur.execute(f'''
            SELECT AVG(duration_hours) as avg_duration
            FROM checkout_history
            WHERE checkin_time IS NOT NULL {date_filter}
        ''', params)
        avg_duration = cur.fetchone()['avg_duration']
        
        # Most used tools
        cur.execute(f'''
            SELECT 
                t.barcode,
                t.tool_name,
                COUNT(*) as usage_count,
                SUM(ch.duration_hours) as total_hours
            FROM checkout_history ch
            JOIN tools t ON ch.tool_barcode = t.barcode
            WHERE ch.checkin_time IS NOT NULL {date_filter}
            GROUP BY t.barcode, t.tool_name
            ORDER BY usage_count DESC
            LIMIT 5
        ''', params)
        most_used = cur.fetchall()
        
        # Most active employees
        cur.execute(f'''
            SELECT 
                e.employee_id,
                e.name,
                e.department,
                COUNT(*) as checkout_count
            FROM checkout_history ch
            JOIN employees e ON ch.employee_id = e.employee_id
            WHERE 1=1 {date_filter}
            GROUP BY e.employee_id, e.name, e.department
            ORDER BY checkout_count DESC
            LIMIT 5
        ''', params)
        most_active = cur.fetchall()
        
        # Tools by health status
        cur.execute('''
            SELECT 
                tip_wear_alert,
                COUNT(*) as count
            FROM tools
            GROUP BY tip_wear_alert
        ''')
        health_status = {row['tip_wear_alert']: row['count'] for row in cur.fetchall()}
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'period': {
                'start_date': start_date or 'All time',
                'end_date': end_date or 'Present'
            },
            'checkout_stats': {
                'total_checkouts': total_checkouts,
                'completed': completed,
                'active': active,
                'average_duration_hours': round(float(avg_duration), 2) if avg_duration else 0
            },
            'most_used_tools': [
                {
                    'barcode': row['barcode'],
                    'tool_name': row['tool_name'],
                    'usage_count': row['usage_count'],
                    'total_hours': float(row['total_hours']) if row['total_hours'] else 0
                }
                for row in most_used
            ],
            'most_active_employees': [
                {
                    'employee_id': row['employee_id'],
                    'name': row['name'],
                    'department': row['department'],
                    'checkout_count': row['checkout_count']
                }
                for row in most_active
            ],
            'health_status': {
                'green': health_status.get('Green', 0),
                'yellow': health_status.get('Yellow', 0),
                'red': health_status.get('Red', 0)
            }
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500