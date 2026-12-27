"""3MF / STL thumbnail gallery for Windows. Python 3.10+.
Install: py -m pip install -r requirements.txt
Run: py main.py
"""
import csv
import html
import io
import os
import queue
import sqlite3
import sys
import tempfile
import threading
import webbrowser
import zipfile
from datetime import datetime, timezone
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from PIL import Image, ImageDraw, ImageTk

SIZE = (180, 150)
VERSION = '1.2.0'
PREFERRED = [
    'Metadata/plate_1.png',
    'Metadata/thumbnail.png',
    'Auxiliaries/.thumbnails/thumbnail_middle.png',
    'Auxiliaries/.thumbnails/thumbnail_3mf.png',
    'Auxiliaries/.thumbnails/thumbnail_small.png',
]


def printable_record_html(record):
    result = str(record.get('result') or 'Not recorded')
    result_class = 'success' if result == 'Success' else 'failure'
    result_badge = (
        f'<span class="result {result_class}">{html.escape(result)}</span>'
    )
    detail_fields = (
        ('Date printed', 'date_printed'),
        ('Model author', 'model_author'),
        ('Model file name', 'model_file_name'),
        ('Model source', 'model_source'),
        ('Printer', 'printer'),
        ('Filament type', 'filament_type'),
        ('Filament brand', 'filament_brand'),
        ('Color(s)', 'colors'),
        ('Print time', 'print_time'),
        ('Quantity', 'quantity'),
        ('Result', 'result'),
        ('Printed for', 'printed_for'),
    )
    details = []
    for label, key in detail_fields:
        value = (
            result_badge
            if key == 'result'
            else html.escape(str(record.get(key) or 'Not recorded'))
        )
        details.append(
            f'<div class="field"><span class="label">{label}</span>'
            f'<span class="value">{value}</span></div>'
        )
    model_name = html.escape(str(record.get('model_name') or 'Untitled print'))
    notes = html.escape(str(record.get('notes') or 'No notes'))
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{model_name} - 3D Print Record</title>
<style>
@page {{ size: 4.25in 5.5in; margin: 0.25in; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; color: #172033; font-family: Arial, sans-serif; }}
body {{ font-size: 9pt; line-height: 1.3; }}
.eyebrow {{ color: #52627a; font-size: 6.5pt; font-weight: bold;
            letter-spacing: 0.08em; text-transform: uppercase; }}
h1 {{ font-size: 17pt; line-height: 1.1; margin: 0.08in 0 0.14in;
      overflow-wrap: anywhere; }}
.result {{ border-radius: 2pt; display: inline-block; font-size: 8pt;
          font-weight: bold; padding: 2pt 5pt; }}
.success {{ background: #dcfce7; color: #166534; }}
.failure {{ background: #fee2e2; color: #991b1b; }}
.record-card {{ border: 1px solid #52627a; padding: 0.12in; }}
.details {{ display: grid; grid-template-columns: 1fr 1fr; gap: 0.12in 0.15in; }}
.field {{ min-width: 0; overflow-wrap: anywhere; }}
.label {{ color: #52627a; display: block; font-size: 7pt; font-weight: bold;
          letter-spacing: 0.04em; margin-bottom: 2pt; text-transform: uppercase; }}
.value {{ white-space: pre-wrap; }}
.notes {{ border-top: 1px solid #aab4c3; margin-top: 0.14in;
          padding-top: 0.1in; overflow-wrap: anywhere; }}
.notes .value {{ display: block; margin-top: 3pt; }}
.print-hint {{ color: #52627a; font-size: 8pt; margin-top: 0.2in; }}
@media screen {{
  body {{ background: #eef2f7; box-shadow: 0 2px 12px #0002; margin: 24px auto;
          min-height: 5.5in; padding: 0.25in; width: 4.25in; }}
}}
@media print {{ .print-hint {{ display: none; }} }}
</style>
</head>
<body>
<main class="record-card">
<div class="eyebrow">3D print record</div>
<h1>{model_name}</h1>
<div class="details">
{''.join(details)}
</div>
<section class="notes">
<span class="label">Notes</span>
<span class="value">{notes}</span>
</section>
</main>
<button class="print-hint" onclick="window.print()">Print this quarter-sheet record</button>
<script>window.addEventListener('load', () => window.print());</script>
</body>
</html>'''


def embedded_preview(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        lookup = {n.lower(): n for n in names}
        candidate = next((lookup[p.lower()] for p in PREFERRED if p.lower() in lookup), None)
        if candidate is None:
            candidates = [n for n in names if n.lower().endswith(('.png', '.jpg', '.jpeg'))]
            if candidates:
                candidate = max(candidates, key=lambda n: archive.getinfo(n).file_size)
        if not candidate:
            return None
        with Image.open(io.BytesIO(archive.read(candidate))) as img:
            return img.convert('RGB').copy()


def render_mesh(path):
    # Matplotlib uses an off-screen renderer, so no second GUI is opened.
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    import numpy as np
    import trimesh

    scene = trimesh.load_scene(str(path))
    if not scene.geometry:
        raise ValueError('No mesh geometry')
    mesh = scene.to_mesh()
    if len(mesh.faces) == 0:
        raise ValueError('Empty mesh')
    faces = mesh.faces
    # Cap triangles for responsive previews on very large files.
    if len(faces) > 12000:
        indices = np.linspace(0, len(faces) - 1, 12000, dtype=int)
        faces = faces[indices]
    triangles = mesh.vertices[faces].astype(float)
    bounds = np.asarray(mesh.bounds, dtype=float)
    center = bounds.mean(axis=0)
    radius = max(float(np.max(bounds[1] - bounds[0])) * 0.6, 0.001)
    fig = Figure(figsize=(2.4, 2.0), dpi=100, facecolor='#f1f5f9')
    ax = fig.add_subplot(111, projection='3d', proj_type='ortho')
    coll = Poly3DCollection(triangles, facecolor='#54a8cf', edgecolor='none', alpha=1)
    ax.add_collection3d(coll)
    ax.set(xlim=(center[0]-radius, center[0]+radius),
           ylim=(center[1]-radius, center[1]+radius),
           zlim=(center[2]-radius, center[2]+radius))
    ax.view_init(elev=25, azim=-55)
    ax.set_axis_off()
    ax.set_box_aspect((1, 1, 1))
    fig.subplots_adjust(left=0, right=1, bottom=0, top=1)
    canvas = FigureCanvasAgg(fig)
    canvas.draw()
    return Image.frombytes('RGBA', canvas.get_width_height(), bytes(canvas.buffer_rgba())).convert('RGB')


def make_thumb(path):
    try:
        if path.suffix.lower() == '.3mf':
            img = embedded_preview(path)
            if img is None:
                img = render_mesh(path)
        else:
            img = render_mesh(path)
        img.thumbnail(SIZE, Image.Resampling.LANCZOS)
        output = Image.new('RGB', SIZE, '#f1f5f9')
        output.paste(img, ((SIZE[0]-img.width)//2, (SIZE[1]-img.height)//2))
        return output
    except Exception:
        output = Image.new('RGB', SIZE, '#f1f5f9')
        d = ImageDraw.Draw(output)
        d.text((20, 60), 'Preview unavailable', fill='#9b3444')
        return output


class Gallery(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f'3D Model Tracker v{VERSION}')
        icon_directory = Path(
            getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)
        )
        icon_path = icon_directory / 'app.ico'
        try:
            with Image.open(icon_path) as icon:
                self._window_icon = ImageTk.PhotoImage(icon.convert('RGBA'))
            self.iconphoto(True, self._window_icon)
        except (OSError, tk.TclError) as exc:
            messagebox.showwarning(
                'Window icon unavailable',
                f'Could not load the window icon from "{icon_path}": {exc}\n'
                'The application will continue without a custom window icon. '
                'Build with main.spec or include app.ico as PyInstaller data.',
                parent=self,
            )
        width, height = 1020, 720
        x = (self.winfo_screenwidth() - width) // 2
        y = (self.winfo_screenheight() - height) // 2
        self.geometry(f'{width}x{height}+{x}+{y}')
        self.minsize(470, 400)
        self.search = tk.StringVar()
        self.recursive = tk.BooleanVar(value=False)
        self.favorites_only = tk.BooleanVar(value=False)
        self.minimum_rating = tk.StringVar(value='Any')
        self.sort_by = tk.StringVar(value='Name (A-Z)')
        self.files = []
        self.cache = {}
        self.preferences = {}
        self.jobs = queue.Queue()
        self.results = queue.Queue()
        self.generation = 0
        self.columns = 0
        self.cards = []
        self.database_path = self.get_database_path()
        self.database = sqlite3.connect(str(self.database_path), check_same_thread=False)
        self.database.execute('PRAGMA foreign_keys = ON')
        self.initialize_database()
        self.folder = tk.StringVar(value=self.load_last_folder())
        self.build()
        self.load_preferences()
        self.protocol('WM_DELETE_WINDOW', self.on_close)
        self.after(100, self.poll)
        self.after(200, self.scan)

    @staticmethod
    def get_database_path():
        app_data = os.getenv('APPDATA')
        base = (
            Path(app_data).expanduser() / '3d-model-tracker'
            if app_data
            else Path.home() / '.3d-model-tracker'
        )
        base.mkdir(parents=True, exist_ok=True)
        return base / 'preferences.sqlite3'

    def initialize_database(self):
        try:
            self.database.execute(
                '''
                CREATE TABLE IF NOT EXISTS model_preferences (
                    path TEXT PRIMARY KEY,
                    rating INTEGER NOT NULL DEFAULT 0
                        CHECK (rating BETWEEN 0 AND 5),
                    favorite INTEGER NOT NULL DEFAULT 0
                        CHECK (favorite IN (0, 1)),
                    description TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                )
                '''
            )
            columns = {
                column[1]
                for column in self.database.execute(
                    'PRAGMA table_info(model_preferences)'
                )
            }
            if 'description' not in columns:
                self.database.execute(
                    "ALTER TABLE model_preferences "
                    "ADD COLUMN description TEXT NOT NULL DEFAULT ''"
                )
            self.database.execute(
                'CREATE INDEX IF NOT EXISTS idx_model_preferences_rating '
                'ON model_preferences(rating)'
            )
            self.database.execute(
                'CREATE INDEX IF NOT EXISTS idx_model_preferences_favorite '
                'ON model_preferences(favorite)'
            )
            self.database.execute(
                '''
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                '''
            )
            self.database.execute(
                '''
                CREATE TABLE IF NOT EXISTS print_records (
                    id INTEGER PRIMARY KEY,
                    model_name TEXT NOT NULL,
                    model_author TEXT NOT NULL DEFAULT '',
                    model_file_name TEXT NOT NULL DEFAULT '',
                    model_source TEXT NOT NULL DEFAULT '',
                    date_printed TEXT NOT NULL,
                    printer TEXT NOT NULL DEFAULT '',
                    filament_type TEXT NOT NULL DEFAULT '',
                    filament_brand TEXT NOT NULL DEFAULT '',
                    colors TEXT NOT NULL DEFAULT '',
                    print_time TEXT NOT NULL DEFAULT '',
                    quantity INTEGER NOT NULL CHECK (quantity > 0),
                    result TEXT NOT NULL CHECK (result IN ('Success', 'Failure')),
                    printed_for TEXT NOT NULL DEFAULT '',
                    notes TEXT NOT NULL DEFAULT ''
                )
                '''
            )
            print_columns = {
                column[1]
                for column in self.database.execute(
                    'PRAGMA table_info(print_records)'
                )
            }
            for column in ('model_author', 'model_file_name'):
                if column not in print_columns:
                    self.database.execute(
                        f"ALTER TABLE print_records "
                        f"ADD COLUMN {column} TEXT NOT NULL DEFAULT ''"
                    )
            self.database.commit()
        except sqlite3.Error as exc:
            messagebox.showerror('Database error', f'Could not initialize preferences: {exc}')

    def load_last_folder(self):
        try:
            row = self.database.execute(
                "SELECT value FROM app_settings WHERE key = 'last_folder'"
            ).fetchone()
            if row:
                saved_folder = Path(row[0]).expanduser()
                if saved_folder.is_dir():
                    return str(saved_folder)
        except sqlite3.Error:
            pass
        return str(Path.home())

    def save_last_folder(self, folder):
        try:
            self.database.execute(
                '''
                INSERT INTO app_settings (key, value)
                VALUES ('last_folder', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                ''',
                (str(folder),),
            )
            self.database.commit()
        except sqlite3.Error as exc:
            messagebox.showerror('Database error', f'Could not save the last folder: {exc}')

    def load_preferences(self):
        try:
            rows = self.database.execute(
                'SELECT path, rating, favorite, description FROM model_preferences'
            ).fetchall()
            self.preferences = {
                path: {
                    'rating': rating,
                    'favorite': bool(favorite),
                    'description': description,
                }
                for path, rating, favorite, description in rows
            }
        except sqlite3.Error as exc:
            messagebox.showerror('Database error', f'Could not load preferences: {exc}')

    def save_preference(self, path, rating=None, favorite=None, description=None):
        key = str(path.resolve())
        current = self.preferences.get(
            key,
            {'rating': 0, 'favorite': False, 'description': ''},
        )
        new_rating = current['rating'] if rating is None else rating
        new_favorite = current['favorite'] if favorite is None else favorite
        new_description = current.get('description', '') if description is None else description
        updated_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
        try:
            self.database.execute(
                '''
                INSERT INTO model_preferences (
                    path, rating, favorite, description, updated_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    rating = excluded.rating,
                    favorite = excluded.favorite,
                    description = excluded.description,
                    updated_at = excluded.updated_at
                ''',
                (key, new_rating, int(new_favorite), new_description, updated_at),
            )
            self.database.commit()
            self.preferences[key] = {
                'rating': new_rating,
                'favorite': bool(new_favorite),
                'description': new_description,
            }
        except sqlite3.Error as exc:
            messagebox.showerror('Database error', f'Could not save preference: {exc}')

    def build(self):
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill='both', expand=True)
        self.viewer_tab = ttk.Frame(self.notebook)
        self.prints_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.viewer_tab, text='Model Viewer')
        self.notebook.add(self.prints_tab, text='Print Tracker')

        bar = ttk.Frame(self.viewer_tab, padding=10)
        bar.pack(fill='x')
        ttk.Label(bar, text='Folder:').pack(side='left')
        ttk.Entry(bar, textvariable=self.folder).pack(side='left', fill='x', expand=True, padx=6)
        ttk.Button(bar, text='Browse...', command=self.browse).pack(side='left')
        ttk.Button(bar, text='Refresh', command=self.scan).pack(side='left', padx=(6, 0))
        ttk.Button(bar, text='Exit', command=self.on_close).pack(side='left', padx=(6, 0))
        tools = ttk.Frame(self.viewer_tab, padding=(10, 0, 10, 8))
        tools.pack(fill='x')
        ttk.Label(tools, text='Search:').pack(side='left')
        ttk.Entry(tools, textvariable=self.search, width=35).pack(side='left', padx=6)
        ttk.Checkbutton(tools, text='Include subfolders', variable=self.recursive, command=self.scan).pack(side='left', padx=12)
        ttk.Checkbutton(tools, text='Favorites only', variable=self.favorites_only, command=self.rebuild).pack(side='left', padx=(0, 12))
        ttk.Label(tools, text='Minimum rating:').pack(side='left')
        rating_filter = ttk.Combobox(
            tools,
            textvariable=self.minimum_rating,
            values=['Any', '1+', '2+', '3+', '4+', '5'],
            state='readonly',
            width=7,
        )
        rating_filter.pack(side='left', padx=(6, 0))
        rating_filter.bind('<<ComboboxSelected>>', lambda _: self.rebuild())
        sort_bar = ttk.Frame(self.viewer_tab, padding=(10, 0, 10, 8))
        sort_bar.pack(fill='x')
        ttk.Label(sort_bar, text='Sort by:').pack(side='left')
        sort_selector = ttk.Combobox(
            sort_bar,
            textvariable=self.sort_by,
            values=['Name (A-Z)', 'Modified (newest)', 'Rating (highest)'],
            state='readonly',
            width=20,
        )
        sort_selector.pack(side='left', padx=6)
        sort_selector.bind('<<ComboboxSelected>>', lambda _: self.rebuild())
        self.status = ttk.Label(self.viewer_tab, text='Ready', padding=(10, 0, 10, 6))
        self.status.pack(fill='x')
        wrap = ttk.Frame(self.viewer_tab)
        wrap.pack(fill='both', expand=True)
        self.canvas = tk.Canvas(wrap, background='#e8edf3', highlightthickness=0)
        scrollbar = ttk.Scrollbar(wrap, orient='vertical', command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.grid_frame = tk.Frame(self.canvas, bg='#e8edf3')
        self.window = self.canvas.create_window((0, 0), window=self.grid_frame, anchor='nw')
        self.grid_frame.bind('<Configure>', lambda e: self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>', self.on_resize)
        self.canvas.bind_all('<MouseWheel>', self.scroll_active_tab)
        self.search.trace_add('write', lambda *_: self.rebuild())
        self.image_context_menu = tk.Menu(self, tearoff=0)
        self.build_prints_tab()

    def scroll_active_tab(self, event):
        if self.notebook.select() == str(self.viewer_tab):
            self.canvas.yview_scroll(int(-event.delta / 120), 'units')
        elif self.notebook.select() == str(self.prints_tab):
            self.print_tree.yview_scroll(int(-event.delta / 120), 'units')

    def build_prints_tab(self):
        controls = ttk.Frame(self.prints_tab, padding=10)
        controls.pack(fill='x')
        ttk.Button(
            controls,
            text='Add print...',
            command=self.add_print_record,
        ).pack(side='left')
        ttk.Button(
            controls,
            text='Edit selected...',
            command=self.edit_print_record,
        ).pack(side='left', padx=(6, 0))
        ttk.Button(
            controls,
            text='Print quarter sheet',
            command=self.print_selected_record,
        ).pack(side='left', padx=(6, 0))
        ttk.Button(
            controls,
            text='Delete selected',
            command=self.delete_print_record,
        ).pack(side='left', padx=(6, 0))
        ttk.Button(
            controls,
            text='Export all to CSV...',
            command=self.export_print_records,
        ).pack(side='left', padx=(6, 0))
        ttk.Button(
            controls,
            text='Back up database...',
            command=self.backup_database,
        ).pack(side='left', padx=(6, 0))

        table_frame = ttk.Frame(self.prints_tab, padding=(10, 0, 10, 10))
        table_frame.pack(fill='both', expand=True)
        columns = (
            ('model_name', 'Model name', 180),
            ('model_author', 'Model author', 140),
            ('model_file_name', 'Model file name', 180),
            ('model_source', 'Model source', 150),
            ('date_printed', 'Date printed', 105),
            ('printer', 'Printer', 130),
            ('filament_type', 'Filament type', 120),
            ('filament_brand', 'Filament brand', 120),
            ('colors', 'Color(s)', 120),
            ('print_time', 'Print time', 95),
            ('quantity', 'Quantity', 75),
            ('result', 'Result', 85),
            ('printed_for', 'Printed for', 140),
            ('notes', 'Notes', 200),
        )
        column_ids = [column[0] for column in columns]
        self.print_tree = ttk.Treeview(
            table_frame,
            columns=column_ids,
            show='headings',
            selectmode='browse',
        )
        for column_id, heading, width in columns:
            self.print_tree.heading(column_id, text=heading)
            self.print_tree.column(column_id, width=width, minwidth=65, stretch=False)
        y_scroll = ttk.Scrollbar(
            table_frame,
            orient='vertical',
            command=self.print_tree.yview,
        )
        x_scroll = ttk.Scrollbar(
            table_frame,
            orient='horizontal',
            command=self.print_tree.xview,
        )
        self.print_tree.configure(
            yscrollcommand=y_scroll.set,
            xscrollcommand=x_scroll.set,
        )
        self.print_tree.grid(row=0, column=0, sticky='nsew')
        y_scroll.grid(row=0, column=1, sticky='ns')
        x_scroll.grid(row=1, column=0, sticky='ew')
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        self.print_tree.bind('<Double-1>', lambda _: self.edit_print_record())
        self.refresh_print_records()

    def refresh_print_records(self):
        try:
            records = self.database.execute(
                '''
                SELECT id, model_name, model_author, model_file_name,
                       model_source, date_printed, printer,
                       filament_type, filament_brand, colors, print_time,
                       quantity, result, printed_for, notes
                FROM print_records
                ORDER BY date_printed DESC, id DESC
                '''
            ).fetchall()
        except sqlite3.Error as exc:
            messagebox.showerror(
                'Database error',
                f'Could not load print records: {exc}',
                parent=self,
            )
            return

        for item in self.print_tree.get_children():
            self.print_tree.delete(item)
        for record in records:
            record_id, *values = record
            self.print_tree.insert('', 'end', iid=str(record_id), values=values)

    def export_print_records(self):
        destination = filedialog.asksaveasfilename(
            parent=self,
            title='Export print records',
            defaultextension='.csv',
            filetypes=(('CSV files', '*.csv'), ('All files', '*.*')),
            initialfile='print-records.csv',
        )
        if not destination:
            return
        fields = (
            'model_name',
            'model_author',
            'model_file_name',
            'model_source',
            'date_printed',
            'printer',
            'filament_type',
            'filament_brand',
            'colors',
            'print_time',
            'quantity',
            'result',
            'printed_for',
            'notes',
        )
        try:
            records = self.database.execute(
                f"SELECT {', '.join(fields)} FROM print_records "
                'ORDER BY date_printed DESC, id DESC'
            ).fetchall()
            with open(destination, 'w', encoding='utf-8-sig', newline='') as csv_file:
                writer = csv.writer(csv_file)
                writer.writerow(fields)
                writer.writerows(records)
        except (OSError, sqlite3.Error) as exc:
            messagebox.showerror(
                'CSV export error',
                f'Could not export print records: {exc}',
                parent=self,
            )
            return
        messagebox.showinfo(
            'CSV export complete',
            f'Exported {len(records)} print records to:\n{destination}',
            parent=self,
        )

    def backup_database(self):
        destination = filedialog.asksaveasfilename(
            parent=self,
            title='Back up database',
            defaultextension='.sqlite3',
            filetypes=(
                ('SQLite database files', '*.sqlite3'),
                ('All files', '*.*'),
            ),
            initialfile='preferences-backup.sqlite3',
        )
        if not destination:
            return
        destination_path = Path(destination).expanduser()
        if destination_path.resolve() == self.database_path.resolve():
            messagebox.showerror(
                'Database backup error',
                'Choose a location different from the active database.',
                parent=self,
            )
            return
        backup = None
        try:
            self.database.commit()
            backup = sqlite3.connect(str(destination_path))
            self.database.backup(backup)
            backup.close()
        except (OSError, sqlite3.Error) as exc:
            if backup is not None:
                backup.close()
            messagebox.showerror(
                'Database backup error',
                f'Could not back up the database: {exc}',
                parent=self,
            )
            return
        messagebox.showinfo(
            'Database backup complete',
            f'Database backup saved to:\n{destination_path}',
            parent=self,
        )

    def add_print_record(self):
        self.open_print_dialog()

    def edit_print_record(self):
        selected = self.print_tree.selection()
        if not selected:
            messagebox.showinfo(
                'Select a print',
                'Select a print record to edit.',
                parent=self,
            )
            return
        self.open_print_dialog(int(selected[0]))

    def print_selected_record(self):
        selected = self.print_tree.selection()
        if not selected:
            messagebox.showinfo(
                'Select a print',
                'Select a print record to print.',
                parent=self,
            )
            return
        record_id = int(selected[0])
        fields = (
            'model_name',
            'model_author',
            'model_file_name',
            'model_source',
            'date_printed',
            'printer',
            'filament_type',
            'filament_brand',
            'colors',
            'print_time',
            'quantity',
            'result',
            'printed_for',
            'notes',
        )
        try:
            row = self.database.execute(
                '''
                SELECT model_name, model_author, model_file_name,
                       model_source, date_printed, printer,
                       filament_type, filament_brand, colors, print_time,
                       quantity, result, printed_for, notes
                FROM print_records
                WHERE id = ?
                ''',
                (record_id,),
            ).fetchone()
        except sqlite3.Error as exc:
            messagebox.showerror(
                'Database error',
                f'Could not load the print record: {exc}',
                parent=self,
            )
            return
        if row is None:
            messagebox.showerror(
                'Print not found',
                'This print record no longer exists.',
                parent=self,
            )
            self.refresh_print_records()
            return

        try:
            with tempfile.NamedTemporaryFile(
                mode='w',
                encoding='utf-8',
                suffix='.html',
                prefix='3d-model-tracker-print-',
                delete=False,
            ) as print_file:
                print_file.write(printable_record_html(dict(zip(fields, row))))
            opened = webbrowser.open(Path(print_file.name).as_uri(), new=2)
        except (OSError, webbrowser.Error) as exc:
            messagebox.showerror(
                'Print preview error',
                f'Could not open the print preview: {exc}',
                parent=self,
            )
            return
        if not opened:
            messagebox.showerror(
                'Print preview error',
                f'Could not open the print preview. The page was saved to:\n{print_file.name}',
                parent=self,
            )

    def delete_print_record(self):
        selected = self.print_tree.selection()
        if not selected:
            messagebox.showinfo(
                'Select a print',
                'Select a print record to delete.',
                parent=self,
            )
            return
        item = self.print_tree.item(selected[0])
        model_name = item['values'][0]
        if not messagebox.askyesno(
            'Delete print record',
            f'Delete the print record for "{model_name}"?',
            icon='warning',
            default=messagebox.NO,
            parent=self,
        ):
            return
        try:
            self.database.execute(
                'DELETE FROM print_records WHERE id = ?',
                (int(selected[0]),),
            )
            self.database.commit()
        except sqlite3.Error as exc:
            self.database.rollback()
            messagebox.showerror(
                'Database error',
                f'Could not delete the print record: {exc}',
                parent=self,
            )
            return
        self.refresh_print_records()

    def open_print_dialog(self, record_id=None):
        values = {
            'model_name': '',
            'model_author': '',
            'model_file_name': '',
            'model_source': '',
            'date_printed': datetime.now().date().isoformat(),
            'printer': '',
            'filament_type': '',
            'filament_brand': '',
            'colors': '',
            'print_time': '',
            'quantity': '1',
            'result': 'Success',
            'printed_for': '',
            'notes': '',
        }
        if record_id is not None:
            try:
                record = self.database.execute(
                    '''
                    SELECT model_name, model_author, model_file_name,
                           model_source, date_printed, printer,
                           filament_type, filament_brand, colors, print_time,
                           quantity, result, printed_for, notes
                    FROM print_records
                    WHERE id = ?
                    ''',
                    (record_id,),
                ).fetchone()
            except sqlite3.Error as exc:
                messagebox.showerror(
                    'Database error',
                    f'Could not load the print record: {exc}',
                    parent=self,
                )
                return
            if record is None:
                messagebox.showerror(
                    'Print not found',
                    'This print record no longer exists.',
                    parent=self,
                )
                self.refresh_print_records()
                return
            values.update(zip(values, record))

        dialog = tk.Toplevel(self)
        dialog.title('Edit print record' if record_id is not None else 'Add print record')
        dialog.transient(self)
        dialog.resizable(True, True)
        form = ttk.Frame(dialog, padding=12)
        form.pack(fill='both', expand=True)
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)

        fields = (
            ('model_name', 'Model name'),
            ('model_author', 'Model author'),
            ('model_file_name', 'Model file name'),
            ('model_source', 'Model source'),
            ('date_printed', 'Date printed (YYYY-MM-DD)'),
            ('printer', 'Printer'),
            ('filament_type', 'Filament type'),
            ('filament_brand', 'Filament brand'),
            ('colors', 'Color(s)'),
            ('print_time', 'Print time'),
            ('quantity', 'Quantity'),
            ('result', 'Result'),
            ('printed_for', 'Printed for'),
        )
        variables = {}
        field_widgets = {}
        for index, (field, label) in enumerate(fields):
            row = index // 2
            column = (index % 2) * 2
            ttk.Label(form, text=label + ':').grid(
                row=row,
                column=column,
                sticky='w',
                padx=(0, 6),
                pady=5,
            )
            if field == 'result':
                variable = tk.StringVar(value=values[field])
                widget = ttk.Combobox(
                    form,
                    textvariable=variable,
                    values=('Success', 'Failure'),
                    state='readonly',
                )
            else:
                variable = tk.StringVar(value=str(values[field]))
                widget = ttk.Entry(form, textvariable=variable)
            variables[field] = variable
            field_widgets[field] = widget
            widget.grid(
                row=row,
                column=column + 1,
                sticky='ew',
                padx=(0, 12),
                pady=5,
            )

        notes_row = (len(fields) + 1) // 2
        ttk.Label(form, text='Notes:').grid(
            row=notes_row,
            column=0,
            sticky='nw',
            padx=(0, 6),
            pady=5,
        )
        notes = tk.Text(form, width=60, height=6, wrap='word')
        notes.grid(
            row=notes_row,
            column=1,
            columnspan=3,
            sticky='nsew',
            pady=5,
        )
        notes.insert('1.0', values['notes'])
        form.rowconfigure(notes_row, weight=1)

        def save():
            model_name = variables['model_name'].get().strip()
            if not model_name:
                messagebox.showerror(
                    'Invalid print record',
                    'Model name is required.',
                    parent=dialog,
                )
                variables['model_name'].set('')
                field_widgets['model_name'].focus_set()
                return
            date_text = variables['date_printed'].get().strip()
            try:
                printed_date = datetime.strptime(date_text, '%Y-%m-%d').date()
            except ValueError:
                messagebox.showerror(
                    'Invalid print record',
                    'Enter the printed date in YYYY-MM-DD format.',
                    parent=dialog,
                )
                return
            if printed_date.isoformat() != date_text:
                messagebox.showerror(
                    'Invalid print record',
                    'Enter the printed date in YYYY-MM-DD format.',
                    parent=dialog,
                )
                return
            try:
                quantity = int(variables['quantity'].get().strip())
                if quantity < 1:
                    raise ValueError
            except ValueError:
                messagebox.showerror(
                    'Invalid print record',
                    'Quantity must be a positive whole number.',
                    parent=dialog,
                )
                return
            record = {
                field: variables[field].get().strip()
                for field, _ in fields
            }
            record.update({
                'model_name': model_name,
                'date_printed': printed_date.isoformat(),
                'quantity': quantity,
                'notes': notes.get('1.0', 'end-1c').strip(),
            })
            if self.save_print_record(record, record_id):
                dialog.destroy()

        buttons = ttk.Frame(form)
        buttons.grid(
            row=notes_row + 1,
            column=0,
            columnspan=4,
            sticky='e',
            pady=(10, 0),
        )
        ttk.Button(buttons, text='Cancel', command=dialog.destroy).pack(side='right')
        ttk.Button(buttons, text='Save', command=save).pack(side='right', padx=(0, 6))
        dialog.bind('<Escape>', lambda _: dialog.destroy())
        dialog.update_idletasks()
        x = max(0, (dialog.winfo_screenwidth() - dialog.winfo_reqwidth()) // 2)
        y = max(0, (dialog.winfo_screenheight() - dialog.winfo_reqheight()) // 2)
        dialog.geometry(f'+{x}+{y}')
        dialog.grab_set()
        dialog.wait_window()

    def save_print_record(self, record, record_id=None):
        values = (
            record['model_name'],
            record['model_author'],
            record['model_file_name'],
            record['model_source'],
            record['date_printed'],
            record['printer'],
            record['filament_type'],
            record['filament_brand'],
            record['colors'],
            record['print_time'],
            record['quantity'],
            record['result'],
            record['printed_for'],
            record['notes'],
        )
        try:
            if record_id is None:
                self.database.execute(
                    '''
                    INSERT INTO print_records (
                        model_name, model_author, model_file_name, model_source,
                        date_printed, printer,
                        filament_type, filament_brand, colors, print_time,
                        quantity, result, printed_for, notes
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''',
                    values,
                )
            else:
                self.database.execute(
                    '''
                    UPDATE print_records
                    SET model_name = ?, model_author = ?, model_file_name = ?,
                        model_source = ?, date_printed = ?, printer = ?,
                        filament_type = ?, filament_brand = ?, colors = ?,
                        print_time = ?, quantity = ?, result = ?, printed_for = ?,
                        notes = ?
                    WHERE id = ?
                    ''',
                    (*values, record_id),
                )
            self.database.commit()
        except sqlite3.Error as exc:
            self.database.rollback()
            messagebox.showerror(
                'Database error',
                f'Could not save the print record: {exc}',
                parent=self,
            )
            return False
        self.refresh_print_records()
        return True

    def browse(self):
        selected = filedialog.askdirectory(initialdir=self.folder.get())
        if selected:
            self.folder.set(selected)
            self.scan()

    def scan(self):
        folder = Path(self.folder.get()).expanduser()
        if not folder.is_dir():
            messagebox.showerror('Folder not found', 'Choose an existing directory.')
            return
        self.save_last_folder(folder.resolve())
        self.generation += 1
        self.cache.clear()
        try:
            iterator = folder.rglob('*') if self.recursive.get() else folder.iterdir()
            self.files = sorted((p for p in iterator if p.is_file() and p.suffix.lower() in ('.3mf', '.stl')),
                                key=lambda p: p.name.casefold())
        except OSError as exc:
            messagebox.showerror('Scan error', str(exc))
            return
        self.rebuild()

    def on_resize(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)
        cols = max(1, event.width // 215)
        if cols != self.columns:
            self.columns = cols
            self.rebuild()

    def rebuild(self):
        if not hasattr(self, 'grid_frame'):
            return
        for card in self.cards:
            card.destroy()
        self.cards.clear()
        needle = self.search.get().casefold().strip()
        selected = [p for p in self.files if needle in p.name.casefold()]
        if self.favorites_only.get():
            selected = [
                path for path in selected
                if self.preferences.get(str(path.resolve()), {}).get('favorite', False)
            ]
        rating_text = self.minimum_rating.get()
        if rating_text != 'Any':
            minimum = 5 if rating_text == '5' else int(rating_text.rstrip('+'))
            selected = [
                path for path in selected
                if self.preferences.get(str(path.resolve()), {}).get('rating', 0) >= minimum
            ]
        if self.sort_by.get() == 'Modified (newest)':
            def modified_sort_key(path):
                try:
                    modified = path.stat().st_mtime
                except OSError:
                    modified = 0
                return (-modified, path.name.casefold())

            selected.sort(key=modified_sort_key)
        elif self.sort_by.get() == 'Rating (highest)':
            selected.sort(
                key=lambda path: (
                    -self.preferences.get(str(path.resolve()), {}).get('rating', 0),
                    path.name.casefold(),
                )
            )
        else:
            selected.sort(key=lambda path: path.name.casefold())
        cols = max(1, self.columns or 4)
        self.status.config(text=f'{len(selected)} models shown  |  {len(self.files)} total  |  Double-click to open')
        generation = self.generation
        for index, path in enumerate(selected):
            card = tk.Frame(self.grid_frame, bg='white', padx=9, pady=9, relief='solid', bd=1)
            card.grid(row=index//cols, column=index%cols, padx=7, pady=7, sticky='n')
            self.cards.append(card)
            image_label = tk.Label(card, text='Loading...', bg='#f1f5f9', width=25, height=10)
            image_label.pack()
            filename = path.name if len(path.name) <= 27 else path.name[:24] + '...'
            name_label = tk.Label(card, text=filename, bg='white', width=26, anchor='w')
            name_label.pack(pady=(6, 0))
            tk.Label(card, text=path.suffix.upper()[1:], bg='white', fg='#64748b', anchor='w').pack(anchor='w')
            preference = self.preferences.get(
                str(path.resolve()),
                {'rating': 0, 'favorite': False, 'description': ''},
            )
            description = preference.get('description', '').strip()
            display_description = (
                description if len(description) <= 27 else description[:24] + '...'
            )
            tk.Label(
                card,
                text=display_description or 'No description added',
                bg='white',
                fg='#475569' if description else '#94a3b8',
                anchor='w',
                width=26,
            ).pack(anchor='w')
            try:
                modified = datetime.fromtimestamp(path.stat().st_mtime).strftime('%Y-%m-%d %H:%M')
            except OSError:
                modified = 'Modified date unavailable'
            tk.Label(
                card,
                text=f'Modified: {modified}',
                bg='white',
                fg='#64748b',
                anchor='w',
                width=26,
            ).pack(anchor='w')
            controls = tk.Frame(card, bg='white')
            controls.pack(fill='x', pady=(5, 0))
            favorite_label = '★ Favorite' if preference['favorite'] else '☆ Favorite'
            favorite_button = tk.Button(
                controls,
                text=favorite_label,
                command=lambda p=path: self.toggle_favorite(p),
                relief='flat',
                bg='white',
                fg='#b7791f' if preference['favorite'] else '#64748b',
                activebackground='white',
                padx=0,
                pady=0,
            )
            favorite_button.pack(side='left')
            stars = tk.Frame(controls, bg='white')
            stars.pack(side='right')
            for rating in range(1, 6):
                star = '★' if rating <= preference['rating'] else '☆'
                tk.Button(
                    stars,
                    text=star,
                    command=lambda p=path, r=rating: self.set_rating(p, r),
                    relief='flat',
                    borderwidth=0,
                    padx=1,
                    pady=0,
                    bg='white',
                    fg='#d97706' if rating <= preference['rating'] else '#94a3b8',
                    activebackground='white',
                ).pack(side='left')
            for widget in (card, image_label, name_label):
                widget.bind('<Double-Button-1>', lambda e, p=path: self.open_model(p))
            image_label.bind(
                '<Button-3>',
                lambda event, p=path: self.show_image_context_menu(event, p),
            )
            cached = self.cache.get(path)
            if cached is not None:
                self.set_image(image_label, cached)
            else:
                self.jobs.put((generation, path, image_label))
        # Launch one background worker per scan; stale tasks are ignored.
        threading.Thread(target=self.worker, args=(generation,), daemon=True).start()

    def worker(self, generation):
        while True:
            try:
                job_generation, path, label = self.jobs.get_nowait()
            except queue.Empty:
                return
            if job_generation != self.generation or job_generation != generation:
                continue
            img = make_thumb(path)
            self.results.put((job_generation, path, label, img))

    def poll(self):
        try:
            while True:
                generation, path, label, image = self.results.get_nowait()
                if generation == self.generation:
                    self.cache[path] = image
                    if label.winfo_exists():
                        self.set_image(label, image)
        except queue.Empty:
            pass
        self.after(100, self.poll)

    @staticmethod
    def set_image(label, image):
        photo = ImageTk.PhotoImage(image)
        label.configure(image=photo, text='', width=SIZE[0], height=SIZE[1])
        label.image = photo

    def show_image_context_menu(self, event, path):
        self.image_context_menu.delete(0, 'end')
        self.image_context_menu.add_command(
            label='Edit description...',
            command=lambda p=path: self.edit_model_description(p),
        )
        self.image_context_menu.add_command(
            label='Rename...',
            command=lambda p=path: self.rename_model(p),
        )
        self.image_context_menu.add_separator()
        self.image_context_menu.add_command(
            label='Delete file...',
            command=lambda p=path: self.delete_model(p),
        )
        try:
            self.image_context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.image_context_menu.grab_release()

    def edit_model_description(self, path):
        key = str(path.resolve())
        preference = self.preferences.get(
            key,
            {'rating': 0, 'favorite': False, 'description': ''},
        )
        description = simpledialog.askstring(
            'Model description',
            'Enter a one-line description (leave blank to clear it):',
            initialvalue=preference.get('description', ''),
            parent=self,
        )
        if description is None:
            return
        description = ' '.join(description.split())
        self.save_preference(path, description=description)
        self.rebuild()

    def rename_model(self, path):
        new_name = simpledialog.askstring(
            'Rename model',
            f'Enter a new name for "{path.name}" (the {path.suffix} extension will be kept):',
            initialvalue=path.stem,
            parent=self,
        )
        if new_name is None:
            return
        new_name = new_name.strip()
        if not new_name or new_name in ('.', '..') or any(
            separator in new_name for separator in (os.sep, os.altsep) if separator
        ):
            messagebox.showerror(
                'Invalid name',
                'Enter a valid file name without a folder path.',
                parent=self,
            )
            return

        target = path.with_name(f'{new_name}{path.suffix}')
        if target.name == path.name:
            return
        if target.exists() and target.resolve() != path.resolve():
            messagebox.showerror(
                'Rename failed',
                f'A file named "{target.name}" already exists.',
                parent=self,
            )
            return

        old_key = str(path.resolve())
        try:
            path.rename(target)
        except OSError as exc:
            messagebox.showerror(
                'Rename failed',
                f'Could not rename "{path.name}": {exc}',
                parent=self,
            )
            return

        new_key = str(target.resolve())
        preference = self.preferences.pop(old_key, None)
        if preference is not None:
            self.preferences[new_key] = preference
        try:
            row = self.database.execute(
                'SELECT rating, favorite, description FROM model_preferences WHERE path = ?',
                (old_key,),
            ).fetchone()
            if row:
                self.database.execute(
                    '''
                    INSERT INTO model_preferences (
                        path, rating, favorite, description, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(path) DO UPDATE SET
                        rating = excluded.rating,
                        favorite = excluded.favorite,
                        description = excluded.description,
                        updated_at = excluded.updated_at
                    ''',
                    (
                        new_key,
                        row[0],
                        row[1],
                        row[2],
                        datetime.now(timezone.utc).isoformat(timespec='seconds'),
                    ),
                )
                self.database.execute(
                    'DELETE FROM model_preferences WHERE path = ?',
                    (old_key,),
                )
            self.database.commit()
        except sqlite3.Error as exc:
            self.database.rollback()
            messagebox.showerror(
                'Database error',
                f'The file was renamed, but its saved preferences could not be updated: {exc}',
                parent=self,
            )
        self.scan()

    def delete_model(self, path):
        confirmed = messagebox.askyesno(
            'Delete model',
            f'Permanently delete "{path.name}"? This cannot be undone.',
            icon='warning',
            default=messagebox.NO,
            parent=self,
        )
        if not confirmed:
            return
        try:
            path.unlink()
        except OSError as exc:
            messagebox.showerror('Delete failed', f'Could not delete "{path.name}": {exc}', parent=self)
            return

        key = str(path.resolve())
        self.cache.pop(path, None)
        self.preferences.pop(key, None)
        try:
            self.database.execute('DELETE FROM model_preferences WHERE path = ?', (key,))
            self.database.commit()
        except sqlite3.Error as exc:
            self.database.rollback()
            messagebox.showerror(
                'Database error',
                f'The file was deleted, but its saved rating and favorite could not be removed: {exc}',
                parent=self,
            )
        self.scan()

    def set_rating(self, path, rating):
        key = str(path.resolve())
        current = self.preferences.get(key, {'rating': 0, 'favorite': False})
        new_rating = 0 if current['rating'] == rating else rating
        self.save_preference(path, rating=new_rating)
        self.rebuild()

    def toggle_favorite(self, path):
        key = str(path.resolve())
        current = self.preferences.get(key, {'rating': 0, 'favorite': False})
        self.save_preference(path, favorite=not current['favorite'])
        self.rebuild()

    def on_close(self):
        self.database.close()
        self.destroy()

    @staticmethod
    def open_model(path):
        try:
            if os.name == 'nt':
                os.startfile(str(path))
            else:
                import subprocess
                subprocess.Popen(['xdg-open', str(path)])
        except Exception as exc:
            messagebox.showerror('Cannot open model', str(exc))


if __name__ == '__main__':
    Gallery().mainloop()
