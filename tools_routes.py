from flask import Blueprint, jsonify, request
import qrcode
from io import BytesIO
import base64
from datetime import datetime

tools_bp = Blueprint('tools', __name__)

def get_db():
    """Get database connection"""
    import psycopg2
    DB_CONFIG = {
        'host': 'localhost',
        'database': 'tool_tracking',
        'user': 'postgres',
        'password': 'Edgeh2005',
        'port': 5432
    }
    return psycopg2.connect(**DB_CONFIG)

def verify_session(session_id):
    """Verify if session is valid"""
    try:
        conn = get_db()
        cur = conn.cursor()
        
        cur.execute('''
            SELECT e.employee_id, e.role 
            FROM sessions s
            JOIN employees e ON s.employee_id = e.employee_id
            WHERE s.session_id = %s AND s.logout_time IS NULL
        ''', (session_id,))
        
        result = cur.fetchone()
        cur.close()
        conn.close()
        
        if result:
            return {
                'valid': True,
                'employee_id': result[0],
                'role': result[1]
            }
        return {'valid': False}
    except Exception as e:
        print(f"Session verification error: {e}")
        return {'valid': False}

def check_permission(role, permission):
    """Check if role has permission"""
    ROLE_PERMISSIONS = {
        'Admin': ['add_tool', 'remove_tool', 'generate_qr', 'view_logs', 'download_reports'],
        'Supervisor': ['add_tool', 'generate_qr', 'view_logs', 'download_reports'],
        'Operator': ['generate_qr']
    }
    return permission in ROLE_PERMISSIONS.get(role, [])

@tools_bp.route('/add', methods=['POST'])
def add_tool():
    """Add a new tool to the system"""
    try:
        data = request.json
        session_id = data.get('session_id')
        tool_data = data.get('tool_data')
        
        # Verify session
        session = verify_session(session_id)
        if not session['valid']:
            return jsonify({'success': False, 'error': 'Invalid session'}), 401
        
        # Check permission
        if not check_permission(session['role'], 'add_tool'):
            return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        # Validate required fields
        if not tool_data.get('barcode') or not tool_data.get('tool_name') or not tool_data.get('company'):
            return jsonify({'success': False, 'error': 'Missing required fields'}), 400
        
        conn = get_db()
        cur = conn.cursor()
        
        # Check if barcode already exists
        cur.execute('SELECT barcode FROM tools WHERE barcode = %s', (tool_data['barcode'],))
        if cur.fetchone():
            cur.close()
            conn.close()
            return jsonify({'success': False, 'error': 'Barcode already exists'}), 400
        
        # Insert tool
        cur.execute('''
            INSERT INTO tools (
                barcode, tool_name, insert_name, insert_code, usage_type,
                estimated_hours, manufacturing_date, company, thickness,
                radius, assigned_rack, health_score, status
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 100, 'available')
        ''', (
            tool_data['barcode'],
            tool_data['tool_name'],
            tool_data.get('insert_name', ''),
            tool_data.get('insert_code', ''),
            tool_data.get('usage_type', 'Finishing'),
            tool_data.get('estimated_hours', 100),
            tool_data.get('manufacturing_date') or None,
            tool_data['company'],
            tool_data.get('thickness', ''),
            tool_data.get('radius', ''),
            tool_data.get('assigned_rack', '')
        ))
        
        # Log the action
        cur.execute('''
            INSERT INTO tool_logs (tool_barcode, action, employee_id, details)
            VALUES (%s, %s, %s, %s)
        ''', (
            tool_data['barcode'],
            'Tool Added',
            session['employee_id'],
            f"Added new tool: {tool_data['tool_name']}"
        ))
        
        conn.commit()
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'message': 'Tool added successfully',
            'barcode': tool_data['barcode']
        })
        
    except Exception as e:
        print(f"Error adding tool: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@tools_bp.route('/delete/<barcode>', methods=['DELETE'])
def delete_tool(barcode):
    """Delete a tool from the system"""
    try:
        session_id = request.args.get('session_id')
        
        # Verify session
        session = verify_session(session_id)
        if not session['valid']:
            return jsonify({'success': False, 'error': 'Invalid session'}), 401
        
        # Check permission
        if not check_permission(session['role'], 'remove_tool'):
            return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        conn = get_db()
        cur = conn.cursor()
        
        # Check if tool exists
        cur.execute('SELECT tool_name FROM tools WHERE barcode = %s', (barcode,))
        tool = cur.fetchone()
        if not tool:
            cur.close()
            conn.close()
            return jsonify({'success': False, 'error': 'Tool not found'}), 404
        
        # Check if tool is checked out
        cur.execute('''
            SELECT COUNT(*) FROM checkout_history 
            WHERE tool_barcode = %s AND checkin_time IS NULL
        ''', (barcode,))
        if cur.fetchone()[0] > 0:
            cur.close()
            conn.close()
            return jsonify({'success': False, 'error': 'Cannot delete checked-out tool'}), 400
        
        # Log the deletion
        cur.execute('''
            INSERT INTO tool_logs (tool_barcode, action, employee_id, details)
            VALUES (%s, %s, %s, %s)
        ''', (
            barcode,
            'Tool Deleted',
            session['employee_id'],
            f"Deleted tool: {tool[0]}"
        ))
        
        # Delete tool
        cur.execute('DELETE FROM tools WHERE barcode = %s', (barcode,))
        
        conn.commit()
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'message': 'Tool deleted successfully'
        })
        
    except Exception as e:
        print(f"Error deleting tool: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500

@tools_bp.route('/qr-generate', methods=['POST'])
def generate_qr():
    """Generate QR code with URL for tool"""
    try:
        data = request.json
        session_id = data.get('session_id')
        barcode = data.get('barcode')
        
        print(f"QR Generation request - Session: {session_id}, Barcode: {barcode}")
        
        # Verify session
        session = verify_session(session_id)
        if not session['valid']:
            return jsonify({'success': False, 'error': 'Invalid session'}), 401
        
        # Check permission
        if not check_permission(session['role'], 'generate_qr'):
            return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        if not barcode:
            return jsonify({'success': False, 'error': 'Barcode required'}), 400
        
        # Get tool details
        conn = get_db()
        cur = conn.cursor()
        
        cur.execute('SELECT tool_name, assigned_rack FROM tools WHERE barcode = %s', (barcode,))
        tool = cur.fetchone()
        
        if not tool:
            cur.close()
            conn.close()
            return jsonify({'success': False, 'error': 'Tool not found'}), 404
        
        tool_name, rack = tool
        
        # Create URL with parameters
        # Change this to your frontend URL when deployed
        frontend_url = os.getenv('FRONTEND_URL', 'https://691f8b4dd8976cd0fd22aa8f--keen-dolphin-83355f.netlify.app/')    
        qr_url = f"{frontend_url}?barcode={barcode}&tool={tool_name}&rack={rack or 'Unassigned'}"
        
        print(f"Generating QR for URL: {qr_url}")
        
        # Generate QR code
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=10,
            border=4,
        )
        qr.add_data(qr_url)
        qr.make(fit=True)
        
        # Create image
        img = qr.make_image(fill_color="black", back_color="white")
        
        # Convert to base64
        buffered = BytesIO()
        img.save(buffered, format="PNG")
        img_str = base64.b64encode(buffered.getvalue()).decode()
        
        # Log the action
        cur.execute('''
            INSERT INTO tool_logs (tool_barcode, action, employee_id, details)
            VALUES (%s, %s, %s, %s)
        ''', (
            barcode,
            'QR Generated',
            session['employee_id'],
            f"Generated QR code for: {tool_name}"
        ))
        
        conn.commit()
        cur.close()
        conn.close()
        
        print("QR code generated successfully")
        
        return jsonify({
            'success': True,
            'qr_code': f'data:image/png;base64,{img_str}',
            'url': qr_url,
            'message': 'QR code generated successfully'
        })
        
    except Exception as e:
        print(f"Error generating QR code: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)}), 500

@tools_bp.route('/update/<barcode>', methods=['PUT'])
def update_tool(barcode):
    """Update tool information"""
    try:
        data = request.json
        session_id = data.get('session_id')
        tool_data = data.get('tool_data')
        
        # Verify session
        session = verify_session(session_id)
        if not session['valid']:
            return jsonify({'success': False, 'error': 'Invalid session'}), 401
        
        # Check permission
        if not check_permission(session['role'], 'add_tool'):  # Using add_tool permission for update
            return jsonify({'success': False, 'error': 'Permission denied'}), 403
        
        conn = get_db()
        cur = conn.cursor()
        
        # Check if tool exists
        cur.execute('SELECT tool_name FROM tools WHERE barcode = %s', (barcode,))
        if not cur.fetchone():
            cur.close()
            conn.close()
            return jsonify({'success': False, 'error': 'Tool not found'}), 404
        
        # Update tool
        cur.execute('''
            UPDATE tools SET
                tool_name = %s,
                insert_name = %s,
                insert_code = %s,
                usage_type = %s,
                estimated_hours = %s,
                manufacturing_date = %s,
                company = %s,
                thickness = %s,
                radius = %s,
                assigned_rack = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE barcode = %s
        ''', (
            tool_data.get('tool_name'),
            tool_data.get('insert_name'),
            tool_data.get('insert_code'),
            tool_data.get('usage_type'),
            tool_data.get('estimated_hours'),
            tool_data.get('manufacturing_date'),
            tool_data.get('company'),
            tool_data.get('thickness'),
            tool_data.get('radius'),
            tool_data.get('assigned_rack'),
            barcode
        ))
        
        # Log the action
        cur.execute('''
            INSERT INTO tool_logs (tool_barcode, action, employee_id, details)
            VALUES (%s, %s, %s, %s)
        ''', (
            barcode,
            'Tool Updated',
            session['employee_id'],
            f"Updated tool information"
        ))
        
        conn.commit()
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'message': 'Tool updated successfully'
        })
        
    except Exception as e:
        print(f"Error updating tool: {e}")
        return jsonify({'success': False, 'error': str(e)}), 500