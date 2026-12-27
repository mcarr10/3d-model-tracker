# 3d-model-tracker

**Version:** 1.2.0

A Python gallery application for browsing 3MF and STL 3D model files on Windows.

The application displays embedded 3MF thumbnails when available and generates preview images for STL files and 3MF files without embedded previews.

## Requirements

- Python 3.10 or newer

## Installation

Install the dependencies from `requirements.txt`:

```powershell
py -m pip install -r requirements.txt
```

To build the Windows executable with PyInstaller, run `pyinstaller --clean main.spec` from the project folder. The spec includes `app.ico` as a bundled data file for the application window icon.

## Run

```powershell
py main.py
```

Select a folder with the **Browse...** button, or enter a folder path directly. Use **Search** to filter models by filename and enable **Include subfolders** to scan recursively. Each model card also displays the file's last modified date. Use **Sort by** to order the gallery by name, newest modified date, or highest star rating. Right-click a preview to rename the model (its extension is preserved) or choose **Delete file...** to permanently delete it after confirming.

Right-click a model preview and choose **Edit description...** to add or change its one-line description. The description is shown on the model card, saved with that model's preferences, and follows the model if its file is renamed.

The application remembers the most recently scanned folder and restores it the next time it starts.

## Print tracking

Open the **Print Tracker** tab to add, edit, and delete print records separately from the model viewer. Records include the model name, model author, model file name and source, printed date, printer, filament type and brand, colors, print time, quantity, success or failure, who it was printed for, and notes. Enter dates as `YYYY-MM-DD`; the date defaults to today and quantity defaults to one.

Select a record and choose **Print quarter sheet** to open a browser print dialog formatted for a US quarter-letter page (4.25 x 5.5 inches) with a border around the print details. Use **Export all to CSV...** to save every print record to a chosen location, or **Back up database...** to create a SQLite backup at a chosen location.

Print records are saved in the same local SQLite database as model preferences.

## Ratings and favorites

Each model card includes a favorite button and five star buttons. Click a star to set or clear that rating, and use **Favorites only** or **Minimum rating** to filter the gallery.

Ratings and favorites are stored locally in a SQLite database. On Windows, the database is saved under `%APPDATA%\3d-model-tracker\preferences.sqlite3`. SQLite is included with Python and requires no additional dependency.
