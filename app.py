from flask import Flask, jsonify, request
from flask_cors import CORS
from datetime import datetime
import psycopg2
from psycopg2.extras import RealDictCursor
import os

app = Flask(__name__)

CORS(app, resources={
    r"/api/*": {
        "origins": [
            "http://localhost:3000",  # Local development
            "https://keen-dolphin-83355f.netlify.app",  # Your Netlify URL
            "https://*.netlify.app"  # All Netlify preview deployments
        ],
        "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type", "Authorization"],
        "supports_credentials": True
    }
})
# Import blueprints
from auth import auth_bp
from tools_routes import tools_bp
from checkout_routes import checkout_bp
from logs_routes import logs_bp

app.register_blueprint(auth_bp, url_prefix='/api/auth')
app.register_blueprint(tools_bp, url_prefix='/api/tools-management')
app.register_blueprint(checkout_bp, url_prefix='/api/checkout')
app.register_blueprint(logs_bp, url_prefix='/api/logs')

# Database configuration - Use environment variable for production
DATABASE_URL = os.getenv('DATABASE_URL')

if DATABASE_URL:
    # Production: Use DATABASE_URL from Render/Railway
    DB_CONFIG = DATABASE_URL
else:
    # Local development
    DB_CONFIG = {
        'host': 'localhost',
        'database': 'tool_tracking',
        'user': 'postgres',
        'password': 'Edgeh2005',  
        'port': 5432
    }

def get_db():
    """Get database connection"""
    if isinstance(DB_CONFIG, str):
        # Production: DATABASE_URL is a connection string
        conn = psycopg2.connect(DB_CONFIG)
    else:
        # Local: DB_CONFIG is a dictionary
        conn = psycopg2.connect(**DB_CONFIG)
    return conn

def init_db():
    """Initialize database with tables"""
    conn = get_db()
    cur = conn.cursor()
    
    # Create employees table
    cur.execute('''
        CREATE TABLE IF NOT EXISTS employees (
            employee_id VARCHAR(50) PRIMARY KEY,
            name VARCHAR(200) NOT NULL,
            password VARCHAR(200) NOT NULL,
            role VARCHAR(50) NOT NULL,
            department VARCHAR(100),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Create racks table
    cur.execute('''
        CREATE TABLE IF NOT EXISTS racks (
            rack_id VARCHAR(50) PRIMARY KEY,
            location_name VARCHAR(100) NOT NULL,
            description TEXT,
            capacity INTEGER DEFAULT 10,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Create tools table with all required fields
    cur.execute('''
        CREATE TABLE IF NOT EXISTS tools (
            barcode VARCHAR(100) PRIMARY KEY,
            tool_name VARCHAR(200) NOT NULL,
            insert_name VARCHAR(200),
            insert_code VARCHAR(100),
            usage_type VARCHAR(50),
            estimated_hours DECIMAL(10,2) DEFAULT 0,
            actual_hours DECIMAL(10,2) DEFAULT 0,
            tip_wear_alert VARCHAR(50) DEFAULT 'Green',
            manufacturing_date DATE,
            company VARCHAR(200),
            thickness VARCHAR(50),
            radius VARCHAR(50),
            health_score INTEGER DEFAULT 100,
            status VARCHAR(50) DEFAULT 'available',
            assigned_rack VARCHAR(50),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (assigned_rack) REFERENCES racks(rack_id)
        )
    ''')
    
    # Create checkout history table
    cur.execute('''
        CREATE TABLE IF NOT EXISTS checkout_history (
            id SERIAL PRIMARY KEY,
            tool_barcode VARCHAR(100) NOT NULL,
            employee_id VARCHAR(50) NOT NULL,
            checkout_time TIMESTAMP NOT NULL,
            checkin_time TIMESTAMP,
            checkout_rack VARCHAR(50),
            checkin_rack VARCHAR(50),
            duration_hours DECIMAL(10,2),
            FOREIGN KEY (tool_barcode) REFERENCES tools(barcode),
            FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
        )
    ''')
    
    # Create tool logs table
    cur.execute('''
        CREATE TABLE IF NOT EXISTS tool_logs (
            id SERIAL PRIMARY KEY,
            tool_barcode VARCHAR(100),
            action VARCHAR(100) NOT NULL,
            employee_id VARCHAR(50),
            details TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (tool_barcode) REFERENCES tools(barcode),
            FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
        )
    ''')
    
    # Create sessions table
    cur.execute('''
        CREATE TABLE IF NOT EXISTS sessions (
            session_id VARCHAR(200) PRIMARY KEY,
            employee_id VARCHAR(50) NOT NULL,
            login_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            logout_time TIMESTAMP,
            FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
        )
    ''')
    
    conn.commit()
    cur.close()
    conn.close()
    
    print("✅ Database tables created successfully")

def add_sample_data():
    """Add sample data for testing"""
    conn = get_db()
    cur = conn.cursor()
    
    # Check if data exists
    cur.execute("SELECT COUNT(*) FROM employees")
    if cur.fetchone()[0] > 0:
        print("📦 Sample data already exists")
        cur.close()
        conn.close()
        return
    
    # Add sample employees (password: 1234 for all)
    employees = [
        ('EMP001', 'Rajesh Kumar', '1234', 'Operator', 'Production'),
        ('EMP002', 'Priya Singh', '1234', 'Supervisor', 'Quality'),
        ('EMP003', 'Amit Sharma', '1234', 'Operator', 'Maintenance'),
        ('ADMIN', 'Admin User', 'admin123', 'Admin', 'Management')
    ]
    
    for emp in employees:
        cur.execute('''
            INSERT INTO employees (employee_id, name, password, role, department)
            VALUES (%s, %s, %s, %s, %s)
        ''', emp)
    
    # Add sample racks
    racks = [
        ('RACK-A-01', 'Rack A Position 1', 'Main tool storage area A', 10),
        ('RACK-A-02', 'Rack A Position 2', 'Main tool storage area A', 10),
        ('RACK-B-01', 'Rack B Position 1', 'Secondary storage area B', 10),
        ('RACK-B-02', 'Rack B Position 2', 'Secondary storage area B', 10),
        ('RACK-C-01', 'Rack C Position 1', 'Specialized tools area C', 10),
    ]
    
    for rack in racks:
        cur.execute('''
            INSERT INTO racks (rack_id, location_name, description, capacity)
            VALUES (%s, %s, %s, %s)
        ''', rack)
    
    # Add sample tools
    tools = [
        ('s25s-mtwnr16', 'MTWNR Boring Bar 25mm', 'WNMG Insert', 'WNMG080408',
         'Finishing', 200, 145, 'Yellow', '2023-01-15', 'Sandvik Coromant',
         '8mm', 'N/A', 68, 'available', 'RACK-A-01'),
        
        ('tool-r16-mill', 'Ball Nose End Mill R16', 'Solid Carbide', 'R16-BN-SC',
         'Finishing', 150, 89, 'Green', '2023-03-20', 'Kennametal',
         '16mm', 'R8', 85, 'available', 'RACK-A-02'),
        
        ('hss-drill-r16', 'HSS Twist Drill 16mm', 'Split Point', 'HSS-SP-16',
         'Roughing', 100, 95, 'Red', '2022-11-10', 'Guhring',
         '16mm', 'N/A', 22, 'available', 'RACK-B-01'),
        
        ('insert-r16-rough', 'Indexable Insert Holder R16', 'RCMT Insert', 'RCMT1204-R16',
         'Roughing', 180, 45, 'Green', '2023-06-05', 'Mitsubishi',
         '12mm', 'N/A', 94, 'available', 'RACK-B-02'),
        
        ('face-mill-80', 'Face Mill Cutter 80mm', 'APKT Insert', 'APKT1604',
         'Finishing', 250, 180, 'Yellow', '2022-08-15', 'Sandvik',
         '16mm', 'N/A', 65, 'available', 'RACK-C-01'),
    ]
    
    for tool in tools:
        cur.execute('''
            INSERT INTO tools (
                barcode, tool_name, insert_name, insert_code, usage_type,
                estimated_hours, actual_hours, tip_wear_alert, manufacturing_date,
                company, thickness, radius, health_score, status, assigned_rack
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ''', tool)
    
    conn.commit()
    cur.close()
    conn.close()
    
    print("✅ Sample data added successfully")
    print("📊 Added: 4 employees, 5 racks, 5 tools")

# API Routes

@app.route('/')
def home():
    return jsonify({
        'message': 'Tool Tracking System API',
        'version': '1.0',
        'status': 'running',
        'environment': 'production' if DATABASE_URL else 'development'
    })

@app.route('/api/tools', methods=['GET'])
def get_all_tools():
    """Get all tools with calculated health score and age"""
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT 
                t.*,
                r.location_name as rack_location,
                EXTRACT(YEAR FROM AGE(CURRENT_DATE, t.manufacturing_date)) as tool_age_years,
                EXTRACT(MONTH FROM AGE(CURRENT_DATE, t.manufacturing_date)) as tool_age_months
            FROM tools t
            LEFT JOIN racks r ON t.assigned_rack = r.rack_id
            ORDER BY t.tool_name
        ''')
        
        tools = cur.fetchall()
        
        # Calculate health score for each tool
        for tool in tools:
            if tool['estimated_hours'] > 0:
                usage_percent = (tool['actual_hours'] / tool['estimated_hours']) * 100
                
                if usage_percent < 70:
                    tool['health_score'] = int(100 - usage_percent)
                    tool['tip_wear_alert'] = 'Green'
                elif usage_percent < 90:
                    tool['health_score'] = int(100 - usage_percent)
                    tool['tip_wear_alert'] = 'Yellow'
                else:
                    tool['health_score'] = max(0, int(100 - usage_percent))
                    tool['tip_wear_alert'] = 'Red'
            
            # Format age
            years = int(tool.get('tool_age_years', 0) or 0)
            months = int(tool.get('tool_age_months', 0) or 0)
            tool['tool_age'] = f"{years} years, {months} months"
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'count': len(tools),
            'tools': tools
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/tools/<barcode>', methods=['GET'])
def get_tool(barcode):
    """Get specific tool details"""
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT 
                t.*,
                r.location_name as rack_location,
                EXTRACT(YEAR FROM AGE(CURRENT_DATE, t.manufacturing_date)) as tool_age_years,
                EXTRACT(MONTH FROM AGE(CURRENT_DATE, t.manufacturing_date)) as tool_age_months
            FROM tools t
            LEFT JOIN racks r ON t.assigned_rack = r.rack_id
            WHERE t.barcode = %s
        ''', (barcode,))
        
        tool = cur.fetchone()
        
        if not tool:
            return jsonify({'error': 'Tool not found'}), 404
        
        # Calculate health score
        if tool['estimated_hours'] > 0:
            usage_percent = (tool['actual_hours'] / tool['estimated_hours']) * 100
            
            if usage_percent < 70:
                tool['health_score'] = int(100 - usage_percent)
                tool['tip_wear_alert'] = 'Green'
            elif usage_percent < 90:
                tool['health_score'] = int(100 - usage_percent)
                tool['tip_wear_alert'] = 'Yellow'
            else:
                tool['health_score'] = max(0, int(100 - usage_percent))
                tool['tip_wear_alert'] = 'Red'
        
        # Format age
        years = int(tool.get('tool_age_years', 0) or 0)
        months = int(tool.get('tool_age_months', 0) or 0)
        tool['tool_age'] = f"{years} years, {months} months"
        
        # Check if currently checked out
        cur.execute('''
            SELECT employee_id, checkout_time 
            FROM checkout_history 
            WHERE tool_barcode = %s AND checkin_time IS NULL
            ORDER BY checkout_time DESC LIMIT 1
        ''', (barcode,))
        
        checkout = cur.fetchone()
        if checkout:
            tool['checked_out_by'] = checkout['employee_id']
            tool['checked_out_at'] = checkout['checkout_time']
            tool['status'] = 'in-use'
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'tool': tool
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/tools/search', methods=['GET'])
def search_tools():
    """Search tools by name, barcode, or code"""
    try:
        query = request.args.get('q', '').lower()
        
        if not query:
            return jsonify({'error': 'Search query required'}), 400
        
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT 
                t.*,
                r.location_name as rack_location
            FROM tools t
            LEFT JOIN racks r ON t.assigned_rack = r.rack_id
            WHERE 
                LOWER(t.barcode) LIKE %s OR
                LOWER(t.tool_name) LIKE %s OR
                LOWER(t.insert_code) LIKE %s OR
                LOWER(t.insert_name) LIKE %s
            ORDER BY t.tool_name
        ''', (f'%{query}%', f'%{query}%', f'%{query}%', f'%{query}%'))
        
        tools = cur.fetchall()
        
        # Calculate health score for each
        for tool in tools:
            if tool['estimated_hours'] > 0:
                usage_percent = (tool['actual_hours'] / tool['estimated_hours']) * 100
                
                if usage_percent < 70:
                    tool['health_score'] = int(100 - usage_percent)
                    tool['tip_wear_alert'] = 'Green'
                elif usage_percent < 90:
                    tool['health_score'] = int(100 - usage_percent)
                    tool['tip_wear_alert'] = 'Yellow'
                else:
                    tool['health_score'] = max(0, int(100 - usage_percent))
                    tool['tip_wear_alert'] = 'Red'
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'query': query,
            'count': len(tools),
            'tools': tools
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/racks', methods=['GET'])
def get_all_racks():
    """Get all rack locations"""
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT 
                r.*,
                COUNT(t.barcode) as tools_count
            FROM racks r
            LEFT JOIN tools t ON r.rack_id = t.assigned_rack
            GROUP BY r.rack_id
            ORDER BY r.rack_id
        ''')
        
        racks = cur.fetchall()
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'count': len(racks),
            'racks': racks
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/employees', methods=['GET'])
def get_all_employees():
    """Get all employees (excluding passwords)"""
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute('''
            SELECT employee_id, name, role, department, created_at
            FROM employees
            ORDER BY name
        ''')
        
        employees = cur.fetchall()
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'count': len(employees),
            'employees': employees
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/stats', methods=['GET'])
def get_statistics():
    """Get dashboard statistics"""
    try:
        conn = get_db()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Total tools
        cur.execute("SELECT COUNT(*) as count FROM tools")
        total_tools = cur.fetchone()['count']
        
        # Available tools
        cur.execute("SELECT COUNT(*) as count FROM tools WHERE status = 'available'")
        available = cur.fetchone()['count']
        
        # In-use tools
        cur.execute('''
            SELECT COUNT(DISTINCT tool_barcode) as count 
            FROM checkout_history 
            WHERE checkin_time IS NULL
        ''')
        in_use = cur.fetchone()['count']
        
        # Tools by health status
        cur.execute('''
            SELECT 
                SUM(CASE WHEN (actual_hours / NULLIF(estimated_hours, 0) * 100) < 70 THEN 1 ELSE 0 END) as green,
                SUM(CASE WHEN (actual_hours / NULLIF(estimated_hours, 0) * 100) BETWEEN 70 AND 90 THEN 1 ELSE 0 END) as yellow,
                SUM(CASE WHEN (actual_hours / NULLIF(estimated_hours, 0) * 100) > 90 THEN 1 ELSE 0 END) as red
            FROM tools
        ''')
        health_stats = cur.fetchone()
        
        # Total racks
        cur.execute("SELECT COUNT(*) as count FROM racks")
        total_racks = cur.fetchone()['count']
        
        # Total employees
        cur.execute("SELECT COUNT(*) as count FROM employees")
        total_employees = cur.fetchone()['count']
        
        cur.close()
        conn.close()
        
        return jsonify({
            'success': True,
            'stats': {
                'total_tools': total_tools,
                'available': available,
                'in_use': in_use,
                'health_green': int(health_stats['green'] or 0),
                'health_yellow': int(health_stats['yellow'] or 0),
                'health_red': int(health_stats['red'] or 0),
                'total_racks': total_racks,
                'total_employees': total_employees
            }
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    print("🚀 Starting Tool Tracking System API")
    print(f"🌍 Environment: {'Production' if DATABASE_URL else 'Development'}")
    print("🔧 Initializing database...")
    
    try:
        init_db()
        add_sample_data()
        print("✅ Database ready!")
    except Exception as e:
        print(f"❌ Database error: {e}")
    
    # Use environment port for production, 5000 for local
    port = int(os.getenv('PORT', 5000))
    app.run(debug=not DATABASE_URL, host='0.0.0.0', port=port)