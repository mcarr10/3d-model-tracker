"""3MF / STL thumbnail gallery for Windows. Python 3.10+.
Install: py -m pip install -r requirements.txt
Run: py main.py
"""
import io
import os
import queue
import sqlite3
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from PIL import Image, ImageDraw, ImageTk

SIZE = (180, 150)
VERSION = '1.0.0'
PREFERRED = [
    'Metadata/plate_1.png',
    'Metadata/thumbnail.png',
    'Auxiliaries/.thumbnails/thumbnail_middle.png',
    'Auxiliaries/.thumbnails/thumbnail_3mf.png',
    'Auxiliaries/.thumbnails/thumbnail_small.png',
]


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
                    updated_at TEXT NOT NULL
                )
                '''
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
                'SELECT path, rating, favorite FROM model_preferences'
            ).fetchall()
            self.preferences = {
                path: {'rating': rating, 'favorite': bool(favorite)}
                for path, rating, favorite in rows
            }
        except sqlite3.Error as exc:
            messagebox.showerror('Database error', f'Could not load preferences: {exc}')

    def save_preference(self, path, rating=None, favorite=None):
        key = str(path.resolve())
        current = self.preferences.get(key, {'rating': 0, 'favorite': False})
        new_rating = current['rating'] if rating is None else rating
        new_favorite = current['favorite'] if favorite is None else favorite
        updated_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
        try:
            self.database.execute(
                '''
                INSERT INTO model_preferences (path, rating, favorite, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    rating = excluded.rating,
                    favorite = excluded.favorite,
                    updated_at = excluded.updated_at
                ''',
                (key, new_rating, int(new_favorite), updated_at),
            )
            self.database.commit()
            self.preferences[key] = {
                'rating': new_rating,
                'favorite': bool(new_favorite),
            }
        except sqlite3.Error as exc:
            messagebox.showerror('Database error', f'Could not save preference: {exc}')

    def build(self):
        bar = ttk.Frame(self, padding=10)
        bar.pack(fill='x')
        ttk.Label(bar, text='Folder:').pack(side='left')
        ttk.Entry(bar, textvariable=self.folder).pack(side='left', fill='x', expand=True, padx=6)
        ttk.Button(bar, text='Browse...', command=self.browse).pack(side='left')
        ttk.Button(bar, text='Refresh', command=self.scan).pack(side='left', padx=(6, 0))
        ttk.Button(bar, text='Exit', command=self.on_close).pack(side='left', padx=(6, 0))
        tools = ttk.Frame(self, padding=(10, 0, 10, 8))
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
        sort_bar = ttk.Frame(self, padding=(10, 0, 10, 8))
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
        self.status = ttk.Label(self, text='Ready', padding=(10, 0, 10, 6))
        self.status.pack(fill='x')
        wrap = ttk.Frame(self)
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
        self.canvas.bind_all('<MouseWheel>', lambda e: self.canvas.yview_scroll(int(-e.delta/120), 'units'))
        self.search.trace_add('write', lambda *_: self.rebuild())
        self.image_context_menu = tk.Menu(self, tearoff=0)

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
            preference = self.preferences.get(str(path.resolve()), {'rating': 0, 'favorite': False})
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
            label='Rename...',
            command=lambda p=path: self.rename_model(p),
        )
        self.image_context_menu.add_command(label=' ', state='disabled')
        self.image_context_menu.add_command(
            label='Delete file...',
            command=lambda p=path: self.delete_model(p),
        )
        try:
            self.image_context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.image_context_menu.grab_release()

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
                'SELECT rating, favorite FROM model_preferences WHERE path = ?',
                (old_key,),
            ).fetchone()
            if row:
                self.database.execute(
                    '''
                    INSERT INTO model_preferences (path, rating, favorite, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(path) DO UPDATE SET
                        rating = excluded.rating,
                        favorite = excluded.favorite,
                        updated_at = excluded.updated_at
                    ''',
                    (
                        new_key,
                        row[0],
                        row[1],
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
                f'The file was renamed, but its saved rating and favorite could not be updated: {exc}',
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
