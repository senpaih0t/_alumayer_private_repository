from flask import Flask, render_template, request, redirect, url_for, send_from_directory, session, flash, jsonify
import os
import sqlite3
from werkzeug.utils import secure_filename
from datetime import datetime, timedelta
import shutil
from functools import wraps

app = Flask(__name__)

# ============ PRODUCTION CONFIGURATION ============
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
DB_PATH = os.path.join(BASE_DIR, "database.db")

app.secret_key = os.environ.get("SECRET_KEY", "alumayer-dms-secure-key-2024")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "Abhi@8314")

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['DB_PATH'] = DB_PATH
app.config['MAX_CONTENT_LENGTH'] = 100 * 1024 * 1024
app.config['SESSION_COOKIE_SECURE'] = True
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=7)

# Create necessary folders
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(os.path.join(BASE_DIR, "backups"), exist_ok=True)

ALLOWED_EXTENSIONS = {'txt', 'pdf', 'png', 'jpg', 'jpeg', 'gif', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'zip', 'rar', '7z'}

# ============ HELPER FUNCTIONS ============

def get_items(folder_path=None):
    """Get items from database - for root or specific folder"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        if folder_path and folder_path != '/' and folder_path != '' and folder_path != 'root':
            c.execute("SELECT * FROM items WHERE folder_path = ? ORDER BY CASE WHEN type='folder' THEN 0 ELSE 1 END, date DESC", ('/' + folder_path,))
        else:
            c.execute("SELECT * FROM items WHERE folder_path = '/' ORDER BY CASE WHEN type='folder' THEN 0 ELSE 1 END, date DESC")
        items = c.fetchall()
        conn.close()
        return items
    except Exception as e:
        print(f"Error in get_items: {e}")
        return []

def get_all_items():
    """Get ALL items from database for dashboard"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT * FROM items ORDER BY CASE WHEN type='folder' THEN 0 ELSE 1 END, date DESC")
        items = c.fetchall()
        conn.close()
        return items
    except Exception as e:
        print(f"Error in get_all_items: {e}")
        return []

def get_storage():
    """Calculate total storage used in MB"""
    total = 0
    if os.path.exists(UPLOAD_FOLDER):
        for root, dirs, files in os.walk(UPLOAD_FOLDER):
            for file in files:
                file_path = os.path.join(root, file)
                total += os.path.getsize(file_path)
    return round(total / (1024 * 1024), 2)

def get_starred_count():
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM items WHERE star = 1")
        count = c.fetchone()[0]
        conn.close()
        return count
    except:
        return 0

def get_recent_items(limit=10):
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT * FROM items ORDER BY date DESC LIMIT ?", (limit,))
        items = c.fetchall()
        conn.close()
        return items
    except:
        return []

def get_weekly_activity():
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        today = datetime.now()
        week_data = []
        labels = []
        for i in range(6, -1, -1):
            date = (today - timedelta(days=i)).strftime("%Y-%m-%d")
            labels.append(date[5:])
            c.execute("SELECT COUNT(*) FROM items WHERE date LIKE ?", (f"{date}%",))
            count = c.fetchone()[0]
            week_data.append(count)
        conn.close()
        return labels, week_data
    except:
        return ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'], [0, 0, 0, 0, 0, 0, 0]

def get_file_type_stats():
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM items WHERE filename LIKE '%.pdf' OR filename LIKE '%.PDF'")
        pdf_count = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM items WHERE filename LIKE '%.doc%' OR filename LIKE '%.txt%' OR filename LIKE '%.md%'")
        doc_count = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM items WHERE filename LIKE '%.jpg%' OR filename LIKE '%.jpeg%' OR filename LIKE '%.png%' OR filename LIKE '%.gif%'")
        image_count = c.fetchone()[0]
        c.execute("SELECT COUNT(*) FROM items WHERE filename NOT LIKE '%.pdf%' AND filename NOT LIKE '%.doc%' AND filename NOT LIKE '%.txt%' AND filename NOT LIKE '%.jpg%' AND filename NOT LIKE '%.jpeg%' AND filename NOT LIKE '%.png%'")
        other_count = c.fetchone()[0]
        conn.close()
        return {'pdf': pdf_count, 'documents': doc_count, 'image': image_count, 'others': other_count}
    except:
        return {'pdf': 0, 'documents': 0, 'image': 0, 'others': 0}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def init_db():
    """Initialize database - NEVER DROPS TABLES, preserves existing data"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        
        c.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT,
                filename TEXT,
                date TEXT,
                star INTEGER DEFAULT 0,
                type TEXT,
                size INTEGER DEFAULT 0,
                folder_path TEXT DEFAULT '/'
            )
        """)
        
        conn.commit()
        conn.close()
        print(f"✅ Database ready at: {DB_PATH}")
        
        # Only sync existing files, never delete
        sync_existing_files()
        
    except Exception as e:
        print(f"❌ Database error: {e}")

def sync_existing_files():
    """Sync existing files from uploads folder - ONLY ADDS, NEVER DELETES"""
    try:
        if not os.path.exists(UPLOAD_FOLDER):
            return
        
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        added = 0
        
        for root, dirs, files in os.walk(UPLOAD_FOLDER):
            for dir_name in dirs:
                rel_path = os.path.relpath(os.path.join(root, dir_name), UPLOAD_FOLDER).replace('\\', '/')
                folder_parent = '/' + os.path.dirname(rel_path) if os.path.dirname(rel_path) != '.' else '/'
                
                c.execute("SELECT * FROM items WHERE filename=? AND type='folder'", (rel_path + '/',))
                if not c.fetchone():
                    c.execute("""
                        INSERT INTO items (name, filename, date, type, size, star, folder_path) 
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (os.path.basename(rel_path), rel_path + '/', datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "folder", 0, 0, folder_parent))
                    added += 1
            
            for file in files:
                rel_path = os.path.relpath(os.path.join(root, file), UPLOAD_FOLDER).replace('\\', '/')
                file_parent = '/' + os.path.dirname(rel_path) if os.path.dirname(rel_path) != '.' else '/'
                
                c.execute("SELECT * FROM items WHERE filename=?", (rel_path,))
                if not c.fetchone():
                    c.execute("""
                        INSERT INTO items (name, filename, date, type, size, star, folder_path) 
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (os.path.basename(rel_path), rel_path, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "file", os.path.getsize(os.path.join(root, file)), 0, file_parent))
                    added += 1
        
        conn.commit()
        conn.close()
        if added > 0:
            print(f"✅ Synced {added} existing items")
            
    except Exception as e:
        print(f"Error syncing: {e}")

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin"):
            flash("Admin login required", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

# Initialize database on startup
init_db()

# ============ ROUTES ============

@app.route("/")
def index():
    admin = session.get("admin", False)
    items = get_items()
    storage = get_storage()
    return render_template("index.html", items=items, storage=storage, admin=admin)

@app.route("/folder/<path:folder_path>")
def view_folder(folder_path):
    admin = session.get("admin", False)
    folder_full = os.path.join(UPLOAD_FOLDER, folder_path)
    
    if not os.path.exists(folder_full):
        flash("Folder not found", "error")
        return redirect(url_for("index"))
    
    items = get_items(folder_path)
    return render_template("folder.html", folder=folder_path, items=items, admin=admin)

@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        if request.form.get("password") == ADMIN_PASSWORD:
            session["admin"] = True
            session.permanent = True
            flash("Login successful!", "success")
            return redirect(url_for("index"))
        else:
            error = "Invalid password"
    return render_template("login.html", error=error)

@app.route("/logout")
def logout():
    session.pop("admin", None)
    flash("Logged out successfully", "success")
    return redirect(url_for("index"))

@app.route("/dashboard")
@admin_required
def dashboard():
    items = get_all_items()
    
    total_files = sum(1 for item in items if item[5] == 'file')
    total_folders = sum(1 for item in items if item[5] == 'folder')
    starred_count = sum(1 for item in items if item[4] == 1)
    
    recent_items = get_recent_items(10)
    storage = get_storage()
    week_labels, week_data = get_weekly_activity()
    file_types = get_file_type_stats()
    
    storage_limit = 5 * 1024
    storage_percent = (storage / storage_limit) * 100 if storage_limit > 0 else 0
    
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        last_month = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
        c.execute("SELECT COUNT(*) FROM items WHERE date < ?", (last_month,))
        old_count = c.fetchone()[0]
        monthly_change = ((len(items) - old_count) / max(old_count, 1)) * 100
        conn.close()
    except:
        monthly_change = 0
    
    return render_template("dashboard.html",
                         total_files=total_files,
                         total_folders=total_folders,
                         starred_files=starred_count,
                         recent_items=recent_items,
                         storage_used=storage,
                         storage_limit=storage_limit,
                         storage_percent=round(storage_percent, 1),
                         week_labels=week_labels,
                         week_data=week_data,
                         pdf_count=file_types['pdf'],
                         doc_count=file_types['documents'],
                         image_count=file_types['image'],
                         other_count=file_types['others'],
                         monthly_change=round(monthly_change, 1))

@app.route("/upload", methods=["POST"])
@admin_required
def upload():
    """Upload files - PERMANENT storage"""
    file_count = 0
    current_folder = request.form.get("current_folder", "")
    
    if 'files' not in request.files:
        flash("No files selected", "error")
        return redirect(request.referrer or url_for("index"))
    
    uploaded_files = request.files.getlist("files")
    
    for file in uploaded_files:
        if file and file.filename:
            if not allowed_file(file.filename):
                flash(f"File type not allowed: {file.filename}", "error")
                continue
            
            filename = secure_filename(file.filename)
            if not filename:
                continue
            
            if current_folder and current_folder != '/' and current_folder != '':
                folder_path = os.path.join(UPLOAD_FOLDER, current_folder)
                os.makedirs(folder_path, exist_ok=True)
                save_path = os.path.join(folder_path, filename)
                db_filename = os.path.join(current_folder, filename)
                folder_path_db = '/' + current_folder
            else:
                save_path = os.path.join(UPLOAD_FOLDER, filename)
                db_filename = filename
                folder_path_db = '/'
            
            counter = 1
            original = filename
            while os.path.exists(save_path):
                name, ext = os.path.splitext(original)
                filename = f"{name}_{counter}{ext}"
                if current_folder and current_folder != '/' and current_folder != '':
                    save_path = os.path.join(folder_path, filename)
                    db_filename = os.path.join(current_folder, filename)
                else:
                    save_path = os.path.join(UPLOAD_FOLDER, filename)
                    db_filename = filename
                counter += 1
            
            try:
                file.save(save_path)
                file_size = os.path.getsize(save_path)
                conn = sqlite3.connect(DB_PATH)
                c = conn.cursor()
                c.execute("""
                    INSERT INTO items (name, filename, date, type, size, star, folder_path) 
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (filename, db_filename, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "file", file_size, 0, folder_path_db))
                conn.commit()
                conn.close()
                file_count += 1
                print(f"✅ Uploaded: {filename}")
            except Exception as e:
                print(f"Error: {e}")
                if os.path.exists(save_path):
                    os.remove(save_path)
    
    if file_count > 0:
        flash(f"✅ Uploaded {file_count} file(s)", "success")
    return redirect(request.referrer or url_for("index"))

@app.route("/create-folder", methods=["POST"])
@admin_required
def create_folder():
    """Create folder - PERMANENT storage"""
    folder_name = request.form.get("folder_name", "").strip()
    current_folder = request.form.get("current_folder", "")
    
    if not folder_name:
        flash("Folder name cannot be empty", "error")
        return redirect(url_for("index"))
    
    safe_name = secure_filename(folder_name)
    if not safe_name:
        flash("Invalid folder name", "error")
        return redirect(url_for("index"))
    
    if current_folder and current_folder != '/' and current_folder != '':
        full_path = os.path.join(UPLOAD_FOLDER, current_folder, safe_name)
        db_folder_path = '/' + current_folder
        db_filename = os.path.join(current_folder, safe_name) + '/'
    else:
        full_path = os.path.join(UPLOAD_FOLDER, safe_name)
        db_folder_path = '/'
        db_filename = safe_name + '/'
    
    if os.path.exists(full_path):
        flash(f"Folder '{folder_name}' already exists", "error")
        return redirect(request.referrer or url_for("index"))
    
    try:
        os.makedirs(full_path)
        
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("""
            INSERT INTO items (name, filename, date, type, size, star, folder_path) 
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (safe_name, db_filename, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "folder", 0, 0, db_folder_path))
        conn.commit()
        conn.close()
        
        flash(f"Folder '{folder_name}' created successfully", "success")
        print(f"✅ Created folder: {full_path}")
        
        if current_folder and current_folder != '/' and current_folder != '':
            return redirect(url_for("view_folder", folder_path=current_folder))
        else:
            return redirect(url_for("index"))
            
    except Exception as e:
        flash(f"Error creating folder: {str(e)}", "error")
        print(f"❌ Folder creation error: {e}")
    
    return redirect(request.referrer or url_for("index"))

@app.route("/delete/<int:item_id>")
@admin_required
def delete(item_id):
    """Delete a file or folder - PERMANENT removal when manually triggered"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT filename, type FROM items WHERE id=?", (item_id,))
        item = c.fetchone()
        
        if item:
            filename = item[0]
            item_type = item[1]
            
            if item_type == 'folder':
                folder_name = filename.rstrip('/')
                folder_path = os.path.join(UPLOAD_FOLDER, folder_name)
                
                if os.path.exists(folder_path):
                    shutil.rmtree(folder_path)
                    print(f"✅ PERMANENTLY DELETED folder: {folder_path}")
                
                c.execute("DELETE FROM items WHERE filename LIKE ?", (folder_name + '/%',))
                c.execute("DELETE FROM items WHERE filename = ?", (folder_name + '/',))
                c.execute("DELETE FROM items WHERE folder_path LIKE ?", ('/' + folder_name + '%',))
                c.execute("DELETE FROM items WHERE id=?", (item_id,))
                
                print(f"✅ PERMANENTLY DELETED all database records for: {folder_name}")
                
            else:
                file_path = os.path.join(UPLOAD_FOLDER, filename)
                if os.path.exists(file_path):
                    os.remove(file_path)
                    print(f"✅ PERMANENTLY DELETED file: {file_path}")
                c.execute("DELETE FROM items WHERE id=?", (item_id,))
            
            conn.commit()
            flash("Permanently deleted", "success")
        else:
            flash("Item not found", "error")
        
        conn.close()
    except Exception as e:
        flash(f"Error deleting: {str(e)}", "error")
        print(f"❌ Delete error: {e}")
    
    return redirect(request.referrer or url_for("index"))

@app.route("/rename/<int:item_id>", methods=["GET", "POST"])
@admin_required
def rename(item_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT name, filename, type, folder_path FROM items WHERE id=?", (item_id,))
    item = c.fetchone()
    conn.close()
    
    if not item:
        flash("Item not found", "error")
        return redirect(url_for("index"))
    
    if request.method == "POST":
        new_name = request.form.get("new_name", "").strip()
        if not new_name:
            flash("Name cannot be empty", "error")
            return render_template("rename.html", old_name=item[0])
        
        new_filename = secure_filename(new_name)
        item_type = item[2]
        old_filename = item[1]
        current_folder_path = item[3]
        
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        
        try:
            if item_type == 'folder':
                old_folder_name = old_filename.rstrip('/')
                old_path = os.path.join(UPLOAD_FOLDER, old_folder_name)
                new_path = os.path.join(UPLOAD_FOLDER, new_filename)
                new_db_filename = new_filename + '/'
                
                c.execute("UPDATE items SET name=?, filename=? WHERE id=?", (new_name, new_db_filename, item_id))
                
                old_prefix = old_folder_name + '/'
                new_prefix = new_filename + '/'
                c.execute("UPDATE items SET filename = REPLACE(filename, ?, ?) WHERE filename LIKE ?", 
                         (old_prefix, new_prefix, old_prefix + '%'))
            else:
                old_path = os.path.join(UPLOAD_FOLDER, old_filename)
                new_path = os.path.join(UPLOAD_FOLDER, new_filename)
                c.execute("UPDATE items SET name=?, filename=? WHERE id=?", (new_name, new_filename, item_id))
            
            if os.path.exists(old_path):
                os.rename(old_path, new_path)
                conn.commit()
                flash("Renamed successfully", "success")
            else:
                flash("Item not found", "error")
        except Exception as e:
            flash(f"Error: {str(e)}", "error")
        
        conn.close()
        
        if current_folder_path and current_folder_path != '/':
            folder_to_return = current_folder_path.lstrip('/')
            if folder_to_return:
                return redirect(url_for("view_folder", folder_path=folder_to_return))
        
        return redirect(url_for("index"))
    
    return render_template("rename.html", old_name=item[0])

@app.route("/star/<int:item_id>")
def star(item_id):
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT star FROM items WHERE id=?", (item_id,))
        result = c.fetchone()
        if result:
            c.execute("UPDATE items SET star=? WHERE id=?", (0 if result[0] else 1, item_id))
            conn.commit()
        conn.close()
    except:
        pass
    return redirect(request.referrer or url_for("index"))

@app.route("/download/<path:filename>")
def download(filename):
    try:
        return send_from_directory(UPLOAD_FOLDER, filename, as_attachment=True)
    except Exception as e:
        flash(f"Error: {str(e)}", "error")
        return redirect(url_for("index"))

@app.route("/view/<path:filename>")
def view_file(filename):
    try:
        return send_from_directory(UPLOAD_FOLDER, filename)
    except Exception as e:
        flash(f"Error: {str(e)}", "error")
        return redirect(url_for("index"))

@app.route("/search")
def search():
    q = request.args.get("q", "")
    admin = session.get("admin", False)
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT * FROM items WHERE name LIKE ? ORDER BY date DESC", (f"%{q}%",))
        items = c.fetchall()
        conn.close()
    except:
        items = []
    return render_template("index.html", items=items, storage=get_storage(), admin=admin)

@app.route("/batch-delete")
@admin_required
def batch_delete():
    """Batch delete - PERMANENT removal"""
    ids = request.args.get('ids', '')
    if not ids:
        flash("No items selected", "error")
        return redirect(url_for("index"))
    
    id_list = ids.split(',')
    success = 0
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    for item_id in id_list:
        try:
            c.execute("SELECT filename, type FROM items WHERE id=?", (item_id,))
            item = c.fetchone()
            if item:
                filename = item[0]
                item_type = item[1]
                
                if item_type == 'folder':
                    folder_name = filename.rstrip('/')
                    folder_path = os.path.join(UPLOAD_FOLDER, folder_name)
                    
                    if os.path.exists(folder_path):
                        shutil.rmtree(folder_path)
                        print(f"✅ PERMANENTLY DELETED folder: {folder_path}")
                    
                    c.execute("DELETE FROM items WHERE filename LIKE ?", (folder_name + '/%',))
                    c.execute("DELETE FROM items WHERE filename = ?", (folder_name + '/',))
                    c.execute("DELETE FROM items WHERE folder_path LIKE ?", ('/' + folder_name + '%',))
                    c.execute("DELETE FROM items WHERE id=?", (item_id,))
                    
                else:
                    file_path = os.path.join(UPLOAD_FOLDER, filename)
                    if os.path.exists(file_path):
                        os.remove(file_path)
                        print(f"✅ PERMANENTLY DELETED file: {file_path}")
                    c.execute("DELETE FROM items WHERE id=?", (item_id,))
                
                success += 1
        except Exception as e:
            print(f"Error deleting item {item_id}: {e}")
    
    conn.commit()
    conn.close()
    flash(f"Permanently deleted {success} items", "success")
    return redirect(request.referrer or url_for("index"))

@app.route("/batch-move")
@admin_required
def batch_move():
    ids = request.args.get('ids', '')
    target = request.args.get('folder', '')
    
    if not ids:
        flash("No items selected", "error")
        return redirect(url_for("index"))
    
    id_list = ids.split(',')
    success = 0
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    for item_id in id_list:
        try:
            c.execute("SELECT filename, name, type, folder_path FROM items WHERE id=?", (item_id,))
            item = c.fetchone()
            if item:
                old_filename = item[0]
                item_type = item[2]
                
                if item_type == 'folder':
                    old_path = os.path.join(UPLOAD_FOLDER, old_filename.rstrip('/'))
                    base_name = old_filename.rstrip('/')
                else:
                    old_path = os.path.join(UPLOAD_FOLDER, old_filename)
                    base_name = os.path.basename(old_filename)
                
                if os.path.exists(old_path):
                    if target:
                        target_path = os.path.join(UPLOAD_FOLDER, target)
                        os.makedirs(target_path, exist_ok=True)
                        if item_type == 'folder':
                            new_filename = os.path.join(target, base_name) + '/'
                            new_path = os.path.join(target_path, base_name)
                        else:
                            new_filename = os.path.join(target, base_name)
                            new_path = os.path.join(target_path, base_name)
                        new_folder_path = '/' + target
                    else:
                        if item_type == 'folder':
                            new_filename = base_name + '/'
                            new_path = os.path.join(UPLOAD_FOLDER, base_name)
                        else:
                            new_filename = base_name
                            new_path = os.path.join(UPLOAD_FOLDER, base_name)
                        new_folder_path = '/'
                    
                    shutil.move(old_path, new_path)
                    c.execute("UPDATE items SET filename=?, name=?, folder_path=? WHERE id=?", 
                             (new_filename, base_name, new_folder_path, item_id))
                    
                    if item_type == 'folder':
                        old_prefix = old_filename.rstrip('/') + '/'
                        new_prefix = new_filename.rstrip('/') + '/'
                        c.execute("UPDATE items SET filename = REPLACE(filename, ?, ?), folder_path = ? WHERE filename LIKE ?", 
                                 (old_prefix, new_prefix, new_folder_path + '/' + base_name, old_prefix + '%'))
                    
                    success += 1
        except Exception as e:
            print(f"Error moving item {item_id}: {e}")
    
    conn.commit()
    conn.close()
    flash(f"Moved {success} items", "success")
    return redirect(request.referrer or url_for("index"))

@app.route("/remove-from-folder/<int:item_id>")
@admin_required
def remove_from_folder(item_id):
    """Move a file from current folder to root"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT filename, name, type, folder_path FROM items WHERE id=?", (item_id,))
        item = c.fetchone()
        
        if item and item[2] == 'file':
            old_filename = item[0]
            old_path = os.path.join(UPLOAD_FOLDER, old_filename)
            
            if os.path.exists(old_path):
                base_name = os.path.basename(old_filename)
                new_path = os.path.join(UPLOAD_FOLDER, base_name)
                shutil.move(old_path, new_path)
                
                c.execute("UPDATE items SET filename=?, folder_path=? WHERE id=?", 
                         (base_name, '/', item_id))
                conn.commit()
                flash("File moved to root directory", "success")
            else:
                flash("File not found", "error")
        else:
            flash("Only files can be removed from folders", "error")
        
        conn.close()
    except Exception as e:
        flash(f"Error: {str(e)}", "error")
    
    return redirect(request.referrer or url_for("index"))

@app.route("/upload-to-folder", methods=["POST"])
@admin_required
def upload_to_folder():
    """Upload file directly to a specific folder - PERMANENT storage"""
    file_count = 0
    folder_path = request.form.get("folder_path", "")
    
    if 'files' not in request.files:
        flash("No files selected", "error")
        return redirect(url_for("view_folder", folder_path=folder_path))
    
    uploaded_files = request.files.getlist("files")
    
    for file in uploaded_files:
        if file and file.filename:
            if not allowed_file(file.filename):
                flash(f"File type not allowed: {file.filename}", "error")
                continue
            
            filename = secure_filename(file.filename)
            if not filename:
                continue
            
            full_folder_path = os.path.join(UPLOAD_FOLDER, folder_path)
            os.makedirs(full_folder_path, exist_ok=True)
            
            save_path = os.path.join(full_folder_path, filename)
            db_filename = os.path.join(folder_path, filename)
            
            counter = 1
            original = filename
            while os.path.exists(save_path):
                name, ext = os.path.splitext(original)
                filename = f"{name}_{counter}{ext}"
                save_path = os.path.join(full_folder_path, filename)
                db_filename = os.path.join(folder_path, filename)
                counter += 1
            
            try:
                file.save(save_path)
                file_size = os.path.getsize(save_path)
                conn = sqlite3.connect(DB_PATH)
                c = conn.cursor()
                c.execute("""
                    INSERT INTO items (name, filename, date, type, size, star, folder_path) 
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (filename, db_filename, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "file", file_size, 0, '/' + folder_path))
                conn.commit()
                conn.close()
                file_count += 1
                print(f"✅ Uploaded to folder {folder_path}: {filename}")
            except Exception as e:
                print(f"Error: {e}")
                if os.path.exists(save_path):
                    os.remove(save_path)
    
    if file_count > 0:
        flash(f"✅ Uploaded {file_count} file(s) to folder", "success")
    return redirect(url_for("view_folder", folder_path=folder_path))

@app.route("/get-folders")
def get_folders():
    folders = []
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT filename FROM items WHERE type='folder'")
        for f in c.fetchall():
            name = f[0].rstrip('/')
            if name:
                folders.append(name)
        conn.close()
    except:
        pass
    return jsonify({'folders': folders})

# NEW ROUTE: Fix folders that are not showing on main page
@app.route("/fix-root-folders")
@admin_required
def fix_root_folders():
    """Move all folders to root that have folder_path != '/'"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        
        # Find all folders that are not in root
        c.execute("SELECT id, name, filename FROM items WHERE type='folder' AND folder_path != '/'")
        folders = c.fetchall()
        
        fixed = 0
        for folder in folders:
            folder_id = folder[0]
            folder_name = folder[1]
            old_filename = folder[2]
            
            # Update to root
            new_filename = folder_name + '/'
            c.execute("UPDATE items SET filename=?, folder_path=? WHERE id=?", 
                     (new_filename, '/', folder_id))
            fixed += 1
            print(f"Fixed folder: {folder_name} -> moved to root")
        
        conn.commit()
        conn.close()
        
        if fixed > 0:
            flash(f"Moved {fixed} folder(s) to root directory. They will now appear on the home page.", "success")
        else:
            flash("All folders are already in root directory.", "info")
        
        return redirect(url_for("index"))
        
    except Exception as e:
        flash(f"Error: {str(e)}", "error")
        return redirect(url_for("index"))

@app.route("/reset-all")
@admin_required
def reset_all():
    """Emergency reset - USE WITH CAUTION"""
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
        print("⚠️ Database deleted (reset)")
    
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            filename TEXT,
            date TEXT,
            star INTEGER DEFAULT 0,
            type TEXT,
            size INTEGER DEFAULT 0,
            folder_path TEXT DEFAULT '/'
        )
    """)
    
    folders_added = 0
    files_added = 0
    
    if os.path.exists(UPLOAD_FOLDER):
        for root, dirs, files in os.walk(UPLOAD_FOLDER):
            for dir_name in dirs:
                rel_path = os.path.relpath(os.path.join(root, dir_name), UPLOAD_FOLDER).replace('\\', '/')
                folder_parent = '/' + os.path.dirname(rel_path) if os.path.dirname(rel_path) != '.' else '/'
                c.execute("""
                    INSERT INTO items (name, filename, date, type, size, star, folder_path) 
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (os.path.basename(rel_path), rel_path + '/', datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "folder", 0, 0, folder_parent))
                folders_added += 1
            
            for file in files:
                rel_path = os.path.relpath(os.path.join(root, file), UPLOAD_FOLDER).replace('\\', '/')
                file_parent = '/' + os.path.dirname(rel_path) if os.path.dirname(rel_path) != '.' else '/'
                c.execute("""
                    INSERT INTO items (name, filename, date, type, size, star, folder_path) 
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (os.path.basename(rel_path), rel_path, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "file", os.path.getsize(os.path.join(root, file)), 0, file_parent))
                files_added += 1
    
    conn.commit()
    conn.close()
    flash(f"Reset complete! Added {folders_added} folders and {files_added} files.", "success")
    return redirect(url_for("index"))

@app.route("/debug")
def debug():
    """Debug route to check system status"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM items")
        db_count = c.fetchone()[0]
        conn.close()
    except:
        db_count = 0
    
    uploads_count = 0
    if os.path.exists(UPLOAD_FOLDER):
        for root, dirs, files in os.walk(UPLOAD_FOLDER):
            uploads_count += len(files)
    
    return {
        'database_records': db_count,
        'files_in_uploads': uploads_count,
        'storage_used_mb': get_storage(),
        'base_directory': BASE_DIR,
        'uploads_path': UPLOAD_FOLDER,
        'database_path': DB_PATH
    }

if __name__ == "__main__":
    # For PythonAnywhere, use:
    # app.run()
    
    # For local development:
    app.run(debug=True, host='0.0.0.0', port=5000)