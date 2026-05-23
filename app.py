from flask import Flask, render_template, request, redirect, url_for, session, flash
import sqlite3
from datetime import datetime, timedelta
import os

app = Flask(__name__)
app.secret_key = 'smartlibrary2024'

DB = 'library.db'

# ── helpers ──────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()

    c.execute('''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        role TEXT NOT NULL,   -- 'admin' or 'user'
        name TEXT,
        branch TEXT
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS books (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        accession TEXT UNIQUE NOT NULL,
        title TEXT NOT NULL,
        author TEXT NOT NULL,
        publisher TEXT,
        year INTEGER,
        status TEXT DEFAULT 'available'
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS issued_books (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book_id INTEGER,
        user_id INTEGER,
        issue_date TEXT,
        due_date TEXT,
        return_date TEXT,
        fine REAL DEFAULT 0,
        status TEXT DEFAULT 'issued',
        FOREIGN KEY(book_id) REFERENCES books(id),
        FOREIGN KEY(user_id) REFERENCES users(id)
    )''')

    c.execute('''CREATE TABLE IF NOT EXISTS gate_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        entry_time TEXT,
        exit_time TEXT,
        FOREIGN KEY(user_id) REFERENCES users(id)
    )''')

    # Default admin
    c.execute("INSERT OR IGNORE INTO users (username,password,role,name,branch) VALUES (?,?,?,?,?)",
              ('admin', 'admin123', 'admin', 'Librarian', 'Library'))
    # Sample student
    c.execute("INSERT OR IGNORE INTO users (username,password,role,name,branch) VALUES (?,?,?,?,?)",
              ('216K1A05A4', 'student123', 'user', 'Manikanta Reddy', 'CSE'))

    # Sample books
    sample_books = [
        ('ACC001','Programming with Java','Balagurusamy E','TMH Publishing','2008'),
        ('ACC002','Engineering Mathematics','Ramana B V','TMH Publishing','2010'),
        ('ACC003','Network Analysis','Van Valkenburg','PHI Learning','2009'),
        ('ACC004','Data Structures','Lipschutz S','McGraw Hill','2011'),
        ('ACC005','Operating Systems','Galvin','Wiley','2012'),
    ]
    for b in sample_books:
        c.execute("INSERT OR IGNORE INTO books (accession,title,author,publisher,year) VALUES (?,?,?,?,?)", b)

    conn.commit()
    conn.close()

def calculate_fine(due_date_str, return_date_str=None):
    due = datetime.strptime(due_date_str, '%Y-%m-%d')
    check = datetime.strptime(return_date_str, '%Y-%m-%d') if return_date_str else datetime.today()
    days_late = (check - due).days
    return max(0, days_late) * 2  # Rs. 2 per day fine

# ── auth routes ───────────────────────────────────────────
@app.route('/', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE username=? AND password=?",
                            (username, password)).fetchone()
        conn.close()
        if user:
            session['user_id']  = user['id']
            session['username'] = user['username']
            session['role']     = user['role']
            session['name']     = user['name']
            return redirect(url_for('admin_dashboard') if user['role']=='admin' else url_for('user_dashboard'))
        flash('Invalid username or password!', 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# ── admin routes ──────────────────────────────────────────
@app.route('/admin')
def admin_dashboard():
    if session.get('role') != 'admin':
        return redirect(url_for('login'))
    conn = get_db()
    total_books     = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
    available_books = conn.execute("SELECT COUNT(*) FROM books WHERE status='available'").fetchone()[0]
    issued_books    = conn.execute("SELECT COUNT(*) FROM issued_books WHERE status='issued'").fetchone()[0]
    total_members   = conn.execute("SELECT COUNT(*) FROM users WHERE role='user'").fetchone()[0]
    overdue         = conn.execute(
        "SELECT COUNT(*) FROM issued_books WHERE status='issued' AND due_date < ?",
        (datetime.today().strftime('%Y-%m-%d'),)).fetchone()[0]
    reservations    = conn.execute("SELECT COUNT(*) FROM issued_books WHERE status='reserved'").fetchone()[0]
    total_fine      = conn.execute("SELECT SUM(fine) FROM issued_books WHERE status='returned'").fetchone()[0] or 0
    conn.close()
    return render_template('admin_dashboard.html',
        total_books=total_books, available_books=available_books,
        issued_books=issued_books, total_members=total_members,
        overdue=overdue, reservations=reservations, total_fine=round(total_fine,2))

# ── manage books ──────────────────────────────────────────
@app.route('/admin/books')
def manage_books():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db()
    books = conn.execute("SELECT * FROM books ORDER BY id DESC").fetchall()
    conn.close()
    return render_template('manage_books.html', books=books)

@app.route('/admin/books/add', methods=['POST'])
def add_book():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    acc   = request.form['accession']
    title = request.form['title']
    auth  = request.form['author']
    pub   = request.form['publisher']
    year  = request.form['year']
    conn  = get_db()
    try:
        conn.execute("INSERT INTO books (accession,title,author,publisher,year) VALUES (?,?,?,?,?)",
                     (acc,title,auth,pub,year))
        conn.commit()
        flash('Book added successfully!', 'success')
    except:
        flash('Accession number already exists!', 'danger')
    conn.close()
    return redirect(url_for('manage_books'))

@app.route('/admin/books/delete/<int:book_id>')
def delete_book(book_id):
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db()
    conn.execute("DELETE FROM books WHERE id=?", (book_id,))
    conn.commit()
    conn.close()
    flash('Book deleted!', 'success')
    return redirect(url_for('manage_books'))

# ── issue books ───────────────────────────────────────────
@app.route('/admin/issue', methods=['GET','POST'])
def issue_book():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    book = user = None
    if request.method == 'POST':
        conn = get_db()
        if 'search_book' in request.form:
            book = conn.execute("SELECT * FROM books WHERE accession=?",
                                (request.form['accession'],)).fetchone()
            if not book: flash('Book not found!','danger')
        elif 'search_user' in request.form:
            book = conn.execute("SELECT * FROM books WHERE accession=?",
                                (request.form['accession'],)).fetchone()
            user = conn.execute("SELECT * FROM users WHERE username=?",
                                (request.form['username'],)).fetchone()
            if not user: flash('User not found!','danger')
        elif 'issue' in request.form:
            book = conn.execute("SELECT * FROM books WHERE id=?",
                                (request.form['book_id'],)).fetchone()
            user = conn.execute("SELECT * FROM users WHERE id=?",
                                (request.form['user_id'],)).fetchone()
            if book and user and book['status']=='available':
                issue_date = datetime.today().strftime('%Y-%m-%d')
                due_date   = (datetime.today() + timedelta(days=14)).strftime('%Y-%m-%d')
                conn.execute("INSERT INTO issued_books (book_id,user_id,issue_date,due_date,status) VALUES (?,?,?,?,?)",
                             (book['id'], user['id'], issue_date, due_date, 'issued'))
                conn.execute("UPDATE books SET status='issued' WHERE id=?", (book['id'],))
                conn.commit()
                flash(f'Book "{book["title"]}" issued to {user["name"]} — due {due_date}', 'success')
                book = user = None
            else:
                flash('Book not available or user not found!','danger')
        conn.close()
    return render_template('issue_return.html', book=book, user=user, mode='issue')

# ── return books ──────────────────────────────────────────
@app.route('/admin/return', methods=['GET','POST'])
def return_book():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    record = None
    if request.method == 'POST':
        conn = get_db()
        if 'fetch' in request.form:
            record = conn.execute('''
                SELECT ib.*, b.title, b.author, b.accession, u.name, u.branch, u.username
                FROM issued_books ib
                JOIN books b ON ib.book_id=b.id
                JOIN users u ON ib.user_id=u.id
                WHERE b.accession=? AND ib.status='issued'
            ''', (request.form['accession'],)).fetchone()
            if not record: flash('No active issue found for this accession!','danger')
        elif 'return_book' in request.form:
            ib_id      = request.form['ib_id']
            book_id    = request.form['book_id']
            return_date= datetime.today().strftime('%Y-%m-%d')
            due_date   = request.form['due_date']
            fine       = calculate_fine(due_date, return_date)
            conn.execute("UPDATE issued_books SET status='returned', return_date=?, fine=? WHERE id=?",
                         (return_date, fine, ib_id))
            conn.execute("UPDATE books SET status='available' WHERE id=?", (book_id,))
            conn.commit()
            flash(f'Book returned! Fine: Rs.{fine:.2f}', 'success' if fine==0 else 'warning')
        conn.close()
    return render_template('issue_return.html', record=record, mode='return')

# ── reports ───────────────────────────────────────────────
@app.route('/admin/reports')
def reports():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db()
    issued_list = conn.execute('''
        SELECT ib.*, b.title, b.accession, u.name, u.username, u.branch
        FROM issued_books ib
        JOIN books b ON ib.book_id=b.id
        JOIN users u ON ib.user_id=u.id
        ORDER BY ib.issue_date DESC
    ''').fetchall()
    conn.close()
    today = datetime.today().strftime('%Y-%m-%d')
    return render_template('reports.html', issued_list=issued_list, today=today)

# ── manage users ──────────────────────────────────────────
@app.route('/admin/users')
def manage_users():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db()
    users = conn.execute("SELECT * FROM users WHERE role='user' ORDER BY id DESC").fetchall()
    conn.close()
    return render_template('manage_users.html', users=users)

@app.route('/admin/users/add', methods=['POST'])
def add_user():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db()
    try:
        conn.execute("INSERT INTO users (username,password,role,name,branch) VALUES (?,?,?,?,?)",
                     (request.form['username'], request.form['password'],
                      'user', request.form['name'], request.form['branch']))
        conn.commit()
        flash('User registered successfully!','success')
    except:
        flash('Username already exists!','danger')
    conn.close()
    return redirect(url_for('manage_users'))

@app.route('/admin/users/delete/<int:user_id>')
def delete_user(user_id):
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db()
    conn.execute("DELETE FROM users WHERE id=?", (user_id,))
    conn.commit()
    conn.close()
    flash('User deleted!','success')
    return redirect(url_for('manage_users'))

# ── gate entry/exit ───────────────────────────────────────
@app.route('/admin/gate', methods=['GET','POST'])
def gate():
    if session.get('role') != 'admin': return redirect(url_for('login'))
    conn = get_db()
    msg = None
    if request.method == 'POST':
        username = request.form['username']
        user = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if user:
            existing = conn.execute(
                "SELECT * FROM gate_log WHERE user_id=? AND exit_time IS NULL", (user['id'],)).fetchone()
            now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            if existing:
                conn.execute("UPDATE gate_log SET exit_time=? WHERE id=?", (now, existing['id']))
                msg = f"Exit recorded for {user['name']} at {now}"
            else:
                conn.execute("INSERT INTO gate_log (user_id, entry_time) VALUES (?,?)", (user['id'], now))
                msg = f"Entry recorded for {user['name']} at {now}"
            conn.commit()
            flash(msg, 'success')
        else:
            flash('User not found!','danger')
    logs = conn.execute('''
        SELECT gl.*, u.name, u.username FROM gate_log gl
        JOIN users u ON gl.user_id=u.id
        ORDER BY gl.id DESC LIMIT 20
    ''').fetchall()
    conn.close()
    return render_template('gate.html', logs=logs)

# ── user routes ───────────────────────────────────────────
@app.route('/user')
def user_dashboard():
    if session.get('role') != 'user': return redirect(url_for('login'))
    conn = get_db()
    uid = session['user_id']
    issued = conn.execute('''
        SELECT ib.*, b.title, b.author FROM issued_books ib
        JOIN books b ON ib.book_id=b.id
        WHERE ib.user_id=? AND ib.status='issued'
    ''', (uid,)).fetchall()
    returned = conn.execute('''
        SELECT ib.*, b.title, b.author FROM issued_books ib
        JOIN books b ON ib.book_id=b.id
        WHERE ib.user_id=? AND ib.status='returned'
    ''', (uid,)).fetchall()
    today = datetime.today().strftime('%Y-%m-%d')
    conn.close()
    return render_template('user_dashboard.html', issued=issued, returned=returned, today=today)

@app.route('/user/search')
def search_books():
    if 'user_id' not in session: return redirect(url_for('login'))
    query = request.args.get('q','')
    conn  = get_db()
    if query:
        books = conn.execute(
            "SELECT * FROM books WHERE title LIKE ? OR author LIKE ? OR accession LIKE ?",
            (f'%{query}%', f'%{query}%', f'%{query}%')).fetchall()
    else:
        books = conn.execute("SELECT * FROM books ORDER BY id DESC LIMIT 50").fetchall()
    conn.close()
    return render_template('search_books.html', books=books, query=query)

if __name__ == '__main__':
    init_db()
    print("\n✅ Smart Library System started!")
    print("🌐 Open your browser and go to: http://127.0.0.1:5000")
    print("\n🔑 Login credentials:")
    print("   Admin   → username: admin       | password: admin123")
    print("   Student → username: 216K1A05A4  | password: student123\n")
    app.run(debug=True)
