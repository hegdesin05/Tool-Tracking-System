from flask import Blueprint, request, jsonify
from datetime import datetime
import secrets
import psycopg2
from psycopg2.extras import RealDictCursor

auth_bp = Blueprint('auth', __name__)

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

# Role-based permissions
PERMISSIONS = {
    'Operator': [
        'view_tools',
        'search_tools',
        'checkout_tool',
        'checkin_tool',
        'view_own_checkouts'
    ],
    'Supervisor': [
        'view_tools',
        'search_tools',
        'checkout_tool',
        'checkin_tool',
        'view_own_checkouts',
        'view_all_checkouts',
        'view_logs',
        'download_reports',
        'add_tool',
        'edit_tool',
        'generate_qr',
        'manage_racks'
    ],
    'Admin': [
        'view_tools',
        'search_tools',
        'checkout_tool',
        'checkin_tool',
        'view_own_checkouts',
        'view_all_checkouts',
        'view_logs',
        'download_reports',
        'add_tool',
        'edit_tool',
        'remove_tool',
        'generate_qr',
        'manage_racks',
        'manage_employees',
        'view_all_sessions',
        'override_actions'
    ]
}

def has_permission(role, permission):
    """Check if role has permission"""
    return permission in PERMISSIONS.get(role, [])

@auth_bp.route('/login', methods=['POST'])
def login():
    """
    Employee login
    
    Request body:
    {
        "employee_id": "EMP001",
        "password": "1234"
    }
    
    Returns:
    {
        "success": true,
        "session_id": "abc123...",
        "employee": {
            "employee_id": "EMP001",
            "name": "Rajesh Kumar",
            "role": "Operator",
            "department": "Production"
        },
        "permissions": ["view_tools", "checkout_tool", ...]
    }
    """
    try:
        data = request.json
        employee_id = data.get('employee_id', '').upper()
        password = data.get('password')
        
        if not employee_id or not password:
            return jsonify({
                'success': False,
                'error': 'Employee ID and password required'
            }), 400
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Verify credentials
        cur.execute('''
            SELECT employee_id, name, password, role, department
            FROM employees
            WHERE employee_id = %s
        ''', (employee_id,))
        
        employee = cur.fetchone()
        
        if not employee:
            return jsonify({
                'success': False,
                'error': 'Invalid employee ID or password'
            }), 401
        
        # Check password (in production, use hashed passwords!)
        if employee['password'] != password:
            return jsonify({
                'success': False,
                'error': 'Invalid employee ID or password'
            }), 401
        
        # Generate session ID
        session_id = secrets.token_urlsafe(32)
        
        # Create session
        cur.execute('''
            INSERT INTO sessions (session_id, employee_id, login_time)
            VALUES (%s, %s, %s)
        ''', (session_id, employee_id, datetime.now()))
        
        conn.commit()
        
        # Get permissions for role
        role = employee['role']
        permissions = PERMISSIONS.get(role, [])
        
        # Remove password from response
        employee_data = {
            'employee_id': employee['employee_id'],
            'name': employee['name'],
            'role': employee['role'],
            'department': employee['department']
        }
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'message': f'Welcome {employee["name"]}!',
            'session_id': session_id,
            'employee': employee_data,
            'permissions': permissions
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@auth_bp.route('/logout', methods=['POST'])
def logout():
    """
    Employee logout
    
    Request body:
    {
        "session_id": "abc123..."
    }
    
    Returns:
    {
        "success": true,
        "message": "Logged out successfully"
    }
    """
    try:
        data = request.json
        session_id = data.get('session_id')
        
        if not session_id:
            return jsonify({
                'success': False,
                'error': 'Session ID required'
            }), 400
        
        conn = get_db()
        cur = conn.cursor()
        
        # Update session with logout time
        cur.execute('''
            UPDATE sessions
            SET logout_time = %s
            WHERE session_id = %s AND logout_time IS NULL
        ''', (datetime.now(), session_id))
        
        if cur.rowcount == 0:
            return jsonify({
                'success': False,
                'error': 'Invalid or expired session'
            }), 401
        
        conn.commit()
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'message': 'Logged out successfully'
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@auth_bp.route('/verify', methods=['POST'])
def verify_session():
    """
    Verify if session is valid
    
    Request body:
    {
        "session_id": "abc123..."
    }
    
    Returns:
    {
        "success": true,
        "valid": true,
        "employee": {...},
        "permissions": [...]
    }
    """
    try:
        data = request.json
        session_id = data.get('session_id')
        
        if not session_id:
            return jsonify({
                'success': False,
                'error': 'Session ID required'
            }), 400
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Check if session exists and is active
        cur.execute('''
            SELECT s.*, e.name, e.role, e.department
            FROM sessions s
            JOIN employees e ON s.employee_id = e.employee_id
            WHERE s.session_id = %s AND s.logout_time IS NULL
        ''', (session_id,))
        
        session = cur.fetchone()
        
        if not session:
            return jsonify({
                'success': True,
                'valid': False,
                'message': 'Session expired or invalid'
            })
        
        # Get permissions
        permissions = PERMISSIONS.get(session['role'], [])
        
        employee_data = {
            'employee_id': session['employee_id'],
            'name': session['name'],
            'role': session['role'],
            'department': session['department']
        }
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'valid': True,
            'employee': employee_data,
            'permissions': permissions
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@auth_bp.route('/check-permission', methods=['POST'])
def check_permission():
    """
    Check if session has specific permission
    
    Request body:
    {
        "session_id": "abc123...",
        "permission": "add_tool"
    }
    
    Returns:
    {
        "success": true,
        "has_permission": true
    }
    """
    try:
        data = request.json
        session_id = data.get('session_id')
        permission = data.get('permission')
        
        if not session_id or not permission:
            return jsonify({
                'success': False,
                'error': 'Session ID and permission required'
            }), 400
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Get employee role from session
        cur.execute('''
            SELECT e.role
            FROM sessions s
            JOIN employees e ON s.employee_id = e.employee_id
            WHERE s.session_id = %s AND s.logout_time IS NULL
        ''', (session_id,))
        
        session = cur.fetchone()
        
        if not session:
            return jsonify({
                'success': False,
                'error': 'Invalid or expired session'
            }), 401
        
        cur.close()
        conn.close()
        
        # Check permission
        has_perm = has_permission(session['role'], permission)
        
        return jsonify({
            'success': True,
            'has_permission': has_perm,
            'role': session['role']
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@auth_bp.route('/sessions', methods=['GET'])
def get_active_sessions():
    """
    Get all active sessions (Admin only)
    
    Query params:
    ?session_id=abc123...
    
    Returns list of active sessions
    """
    try:
        session_id = request.args.get('session_id')
        
        if not session_id:
            return jsonify({
                'success': False,
                'error': 'Session ID required'
            }), 400
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Verify admin permission
        cur.execute('''
            SELECT e.role
            FROM sessions s
            JOIN employees e ON s.employee_id = e.employee_id
            WHERE s.session_id = %s AND s.logout_time IS NULL
        ''', (session_id,))
        
        session = cur.fetchone()
        
        if not session or session['role'] != 'Admin':
            return jsonify({
                'success': False,
                'error': 'Admin access required'
            }), 403
        
        # Get all active sessions
        cur.execute('''
            SELECT 
                s.session_id,
                s.employee_id,
                e.name,
                e.role,
                e.department,
                s.login_time
            FROM sessions s
            JOIN employees e ON s.employee_id = e.employee_id
            WHERE s.logout_time IS NULL
            ORDER BY s.login_time DESC
        ''')
        
        sessions = cur.fetchall()
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'count': len(sessions),
            'sessions': sessions
        })
        
    except Exception as e:
        return jsonify({
            'success': False,
            'error': str(e)
        }), 500

@auth_bp.route('/permissions', methods=['GET'])
def get_role_permissions():
    """
    Get all permissions for all roles
    
    Returns:
    {
        "success": true,
        "permissions": {
            "Operator": [...],
            "Supervisor": [...],
            "Admin": [...]
        }
    }
    """
    return jsonify({
        'success': True,
        'permissions': PERMISSIONS
    })