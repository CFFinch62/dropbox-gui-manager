#!/usr/bin/env python3
"""
Dropbox GUI Manager - Enhanced Edition
A comprehensive GUI for managing Dropbox CLI with folder size display and search

Author: Chuck Finch
Company: Fragillidae Software
Email: info@fragillidaesoftware.com
License: MIT License

Copyright (c) 2025 Fragillidae Software

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import os
import sys
import socket
from contextlib import closing
import subprocess
import time
import threading

class DropboxCommand:
    """Communication with Dropbox daemon via command socket"""
    class CouldntConnectError(Exception): pass
    class BadConnectionError(Exception): pass
    class EOFError(Exception): pass
    class CommandError(Exception): pass

    def __init__(self, timeout=5):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(timeout)
        try:
            self.s.connect(os.path.expanduser('~/.dropbox/command_socket'))
        except socket.error:
            raise DropboxCommand.CouldntConnectError()
        self.f = self.s.makefile("rw", 4096)

    def close(self):
        self.f.close()
        self.s.close()

    def __readline(self):
        try:
            toret = self.f.readline().rstrip("\n")
        except socket.error:
            raise DropboxCommand.BadConnectionError()
        if toret == '':
            raise DropboxCommand.EOFError()
        else:
            return toret

    def send_command(self, name, args):
        self.f.write(name)
        self.f.write("\n")
        self.f.writelines(("\t".join([k] + ([v]
                                            if isinstance(v, str) else
                                            list(v))) + "\n")
                          for k,v in args.items())
        self.f.write("done\n")
        self.f.flush()

        ok = self.__readline() == "ok"

        if ok:
            toret = {}
            for i in range(21):
                if i == 20:
                    raise Exception("close this connection!")

                line = self.__readline()
                if line == "done":
                    break

                argval = line.split("\t")
                toret[argval[0]] = argval[1:]

            return toret
        else:
            problems = []
            for i in range(21):
                if i == 20:
                    raise Exception("close this connection!")

                line = self.__readline()
                if line == "done":
                    break

                problems.append(line)

            raise DropboxCommand.CommandError("\n".join(problems))

    def __getattr__(self, name):
        def __spec_command(**kw):
            return self.send_command(str(name), kw)
        return __spec_command


class DropboxGUIEnhanced:
    def __init__(self, root):
        self.root = root
        self.root.title("Dropbox Manager - Enhanced Edition")
        self.root.geometry("1100x750")
        
        # Get Dropbox folder path
        self.dropbox_path = os.path.expanduser("~/Dropbox")
        if not os.path.exists(self.dropbox_path):
            messagebox.showerror("Error", "Dropbox folder not found at ~/Dropbox")
            sys.exit(1)
        
        # Current directory for file browser
        self.current_dir = self.dropbox_path
        
        # Cache for folder sizes
        self.size_cache = {}
        
        # Auto-refresh settings
        self.auto_refresh_interval = 30  # seconds
        self.auto_refresh_timer = None
        
        # Create UI
        self.create_widgets()
        
        # Check if Dropbox is running
        self.check_dropbox_status()
        
        # Load current exclusions
        self.load_exclusions()
        
        # Load directory tree
        self.load_directory()
        
        # Start auto-refresh timer
        self.start_auto_refresh()

    def create_widgets(self):
        # Main container
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # Configure grid weights
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(0, weight=1)
        main_frame.rowconfigure(3, weight=1)
        
        # Status bar at top
        status_frame = ttk.LabelFrame(main_frame, text="Dropbox Status", padding="5")
        status_frame.grid(row=0, column=0, sticky=(tk.W, tk.E), pady=(0, 10))
        status_frame.columnconfigure(0, weight=1)
        
        self.status_label = ttk.Label(status_frame, text="Checking...", font=('TkDefaultFont', 10, 'bold'))
        self.status_label.grid(row=0, column=0, sticky=tk.W)
        
        self.sync_status_label = ttk.Label(status_frame, text="", font=('TkDefaultFont', 9))
        self.sync_status_label.grid(row=1, column=0, sticky=tk.W)
        
        # Control buttons
        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=1, column=0, sticky=(tk.W, tk.E), pady=(0, 10))
        
        ttk.Button(button_frame, text="🔄 Refresh All", 
                  command=self.refresh_all).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="▶ Start Dropbox", 
                  command=self.start_dropbox).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="⏹ Stop Dropbox", 
                  command=self.stop_dropbox).pack(side=tk.LEFT, padx=5)
        
        # About button
        ttk.Button(button_frame, text="ℹ About", 
                  command=self.show_about).pack(side=tk.RIGHT, padx=5)
        
        # Auto-refresh controls
        ttk.Label(button_frame, text="Auto-refresh:").pack(side=tk.LEFT, padx=(20, 5))
        self.refresh_interval_var = tk.StringVar(value=str(self.auto_refresh_interval))
        refresh_spinbox = ttk.Spinbox(button_frame, from_=10, to=300, width=5,
                                     textvariable=self.refresh_interval_var,
                                     command=self.update_refresh_interval)
        refresh_spinbox.pack(side=tk.LEFT, padx=2)
        ttk.Label(button_frame, text="sec").pack(side=tk.LEFT, padx=(2, 5))
        
        self.auto_refresh_enabled = tk.BooleanVar(value=True)
        ttk.Checkbutton(button_frame, text="Enable", 
                       variable=self.auto_refresh_enabled,
                       command=self.toggle_auto_refresh).pack(side=tk.LEFT, padx=5)
        
        # Search frame
        search_frame = ttk.Frame(main_frame)
        search_frame.grid(row=2, column=0, sticky=(tk.W, tk.E), pady=(0, 10))
        
        ttk.Label(search_frame, text="Search folders:").pack(side=tk.LEFT, padx=5)
        self.search_var = tk.StringVar()
        self.search_var.trace('w', lambda *args: self.filter_tree())
        search_entry = ttk.Entry(search_frame, textvariable=self.search_var, width=30)
        search_entry.pack(side=tk.LEFT, padx=5)
        ttk.Button(search_frame, text="Clear", 
                  command=lambda: self.search_var.set("")).pack(side=tk.LEFT, padx=5)
        
        # Main content area with two panes
        paned = ttk.PanedWindow(main_frame, orient=tk.HORIZONTAL)
        paned.grid(row=3, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # Left pane - Directory Browser
        left_frame = ttk.Frame(paned)
        paned.add(left_frame, weight=2)
        
        # Directory navigation
        nav_frame = ttk.Frame(left_frame)
        nav_frame.pack(fill=tk.X, pady=(0, 5))
        
        ttk.Label(nav_frame, text="Current:").pack(side=tk.LEFT, padx=5)
        self.path_label = ttk.Label(nav_frame, text="", relief=tk.SUNKEN)
        self.path_label.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        ttk.Button(nav_frame, text="↑ Up", command=self.go_up).pack(side=tk.LEFT)
        ttk.Button(nav_frame, text="🏠 Home", command=self.go_home).pack(side=tk.LEFT, padx=2)
        
        # Directory tree with columns
        tree_frame = ttk.Frame(left_frame)
        tree_frame.pack(fill=tk.BOTH, expand=True)
        
        scrollbar_tree = ttk.Scrollbar(tree_frame)
        scrollbar_tree.pack(side=tk.RIGHT, fill=tk.Y)
        
        self.tree = ttk.Treeview(tree_frame, 
                                columns=('size', 'status'),
                                yscrollcommand=scrollbar_tree.set,
                                selectmode='extended')
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar_tree.config(command=self.tree.yview)
        
        self.tree.heading('#0', text='Folder Name')
        self.tree.heading('size', text='Size')
        self.tree.heading('status', text='Status')
        
        self.tree.column('#0', width=300)
        self.tree.column('size', width=100)
        self.tree.column('status', width=100)
        
        self.tree.bind('<Double-Button-1>', self.on_double_click)
        
        # Info label
        self.info_label = ttk.Label(left_frame, text="", relief=tk.SUNKEN)
        self.info_label.pack(fill=tk.X, pady=(5, 0))
        self.tree.bind('<<TreeviewSelect>>', self.on_tree_select)
        
        # Buttons for exclusion management
        button_tree_frame = ttk.Frame(left_frame)
        button_tree_frame.pack(fill=tk.X, pady=(5, 0))
        
        ttk.Button(button_tree_frame, text="➖ Exclude Selected", 
                  command=self.exclude_selected).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_tree_frame, text="➕ Include Selected", 
                  command=self.include_selected).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_tree_frame, text="📏 Calculate Sizes", 
                  command=self.calculate_sizes).pack(side=tk.LEFT, padx=5)
        
        # Right pane - Current Exclusions
        right_frame = ttk.LabelFrame(paned, text="Currently Excluded Folders", padding="5")
        paned.add(right_frame, weight=1)
        
        # Stats frame
        stats_frame = ttk.Frame(right_frame)
        stats_frame.pack(fill=tk.X, pady=(0, 5))
        self.exclusion_count_label = ttk.Label(stats_frame, text="0 folders excluded")
        self.exclusion_count_label.pack()
        
        scrollbar_excluded = ttk.Scrollbar(right_frame)
        scrollbar_excluded.pack(side=tk.RIGHT, fill=tk.Y)
        
        self.excluded_listbox = tk.Listbox(right_frame, 
                                           yscrollcommand=scrollbar_excluded.set,
                                           selectmode=tk.EXTENDED,
                                           font=('TkDefaultFont', 9))
        self.excluded_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar_excluded.config(command=self.excluded_listbox.yview)
        
        # Bottom buttons for excluded list
        button_excluded_frame = ttk.Frame(right_frame)
        button_excluded_frame.pack(fill=tk.X, pady=(5, 0))
        
        ttk.Button(button_excluded_frame, text="✓ Remove from Exclusions", 
                  command=self.remove_from_exclusions).pack(fill=tk.X, pady=2)
        ttk.Button(button_excluded_frame, text="📋 Copy List", 
                  command=self.copy_exclusion_list).pack(fill=tk.X, pady=2)

    def format_size(self, size_bytes):
        """Format bytes to human-readable size"""
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if size_bytes < 1024.0:
                return f"{size_bytes:.1f} {unit}"
            size_bytes /= 1024.0
        return f"{size_bytes:.1f} PB"

    def get_folder_size(self, path):
        """Get folder size (from cache or calculate)"""
        if path in self.size_cache:
            return self.size_cache[path]
        return None

    def calculate_folder_size(self, path):
        """Calculate folder size (slow operation)"""
        total_size = 0
        try:
            for dirpath, dirnames, filenames in os.walk(path):
                for f in filenames:
                    fp = os.path.join(dirpath, f)
                    if os.path.exists(fp):
                        total_size += os.path.getsize(fp)
        except (PermissionError, OSError):
            return 0
        return total_size

    def calculate_sizes(self):
        """Calculate sizes for visible folders in background"""
        def calculate():
            items = self.tree.get_children()
            for item in items:
                folder_name = self.tree.item(item)['text']
                full_path = os.path.join(self.current_dir, folder_name)
                
                size = self.calculate_folder_size(full_path)
                self.size_cache[full_path] = size
                
                # Update tree item
                self.tree.set(item, 'size', self.format_size(size))
            
            self.update_status("Size calculation complete", "green")
        
        self.update_status("Calculating folder sizes...", "blue")
        thread = threading.Thread(target=calculate, daemon=True)
        thread.start()

    def check_dropbox_status(self):
        """Check if Dropbox daemon is running"""
        pidfile = os.path.expanduser("~/.dropbox/dropbox.pid")
        
        try:
            with open(pidfile, "r") as f:
                pid = int(f.read())
            with open(f"/proc/{pid}/cmdline", "r") as f:
                cmdline = f.read().lower()
            if "dropbox" in cmdline:
                self.update_status("✓ Dropbox is running", "green")
                self.get_sync_status()
                return True
        except:
            pass
        
        self.update_status("✗ Dropbox is not running", "red")
        self.sync_status_label.config(text="")
        return False

    def get_sync_status(self):
        """Get current sync status from daemon"""
        try:
            with closing(DropboxCommand()) as dc:
                try:
                    lines = dc.get_dropbox_status()['status']
                    if len(lines) == 0:
                        self.sync_status_label.config(text="Status: Idle")
                    else:
                        status_text = " | ".join(lines[:2])  # Show first 2 status lines
                        self.sync_status_label.config(text=f"Status: {status_text}")
                except:
                    self.sync_status_label.config(text="Status: Unknown")
        except:
            pass

    # Removed show_sync_status method

    def update_status(self, text, color="black"):
        """Update status label"""
        self.status_label.config(text=text, foreground=color)

    def refresh_all(self):
        """Refresh everything"""
        self.check_dropbox_status()
        self.load_exclusions()
        self.load_directory()

    def load_exclusions(self):
        """Load currently excluded directories from Dropbox"""
        self.excluded_listbox.delete(0, tk.END)
        
        try:
            with closing(DropboxCommand()) as dc:
                try:
                    paths = dc.get_ignore_set()['ignore_set']
                    exclusions = sorted([os.path.relpath(p, self.dropbox_path) for p in paths])
                    
                    for path in exclusions:
                        self.excluded_listbox.insert(tk.END, path)
                    
                    count = len(exclusions)
                    self.exclusion_count_label.config(
                        text=f"{count} folder{'s' if count != 1 else ''} excluded")
                    
                    if not exclusions:
                        self.excluded_listbox.insert(tk.END, "(No exclusions)")
                        
                except KeyError:
                    messagebox.showerror("Error", "Couldn't get exclusions: daemon not responding")
                except DropboxCommand.CommandError as e:
                    messagebox.showerror("Error", f"Error getting exclusions: {e}")
                    
        except DropboxCommand.CouldntConnectError:
            self.excluded_listbox.insert(tk.END, "(Dropbox not running)")
            self.exclusion_count_label.config(text="Dropbox not running")

    def is_excluded(self, path):
        """Check if a path is in the exclusion list"""
        # Get relative path
        try:
            rel_path = os.path.relpath(path, self.dropbox_path)
            
            # Check against exclusion list
            for i in range(self.excluded_listbox.size()):
                item = self.excluded_listbox.get(i)
                if item == rel_path or rel_path.startswith(item + os.sep):
                    return True
        except:
            pass
        return False

    def get_file_status(self, path):
        """Get sync status for a file or folder from Dropbox daemon"""
        try:
            with closing(DropboxCommand(timeout=2)) as dc:
                try:
                    result = dc.icon_overlay_file_status(path=path)
                    if 'status' in result and result['status']:
                        # Capitalize first letter of status
                        status = result['status'][0]
                        return status.capitalize()
                except DropboxCommand.CommandError:
                    pass
        except DropboxCommand.CouldntConnectError:
            pass
        return None

    def load_directory(self, path=None):
        """Load directory tree"""
        if path is None:
            path = self.current_dir
        
        self.current_dir = path
        rel_path = path.replace(self.dropbox_path, "~Dropbox")
        self.path_label.config(text=rel_path)
        
        # Clear tree
        self.tree.delete(*self.tree.get_children())
        
        # Get all directories
        try:
            items = []
            for item in os.listdir(path):
                item_path = os.path.join(path, item)
                if os.path.isdir(item_path) and not item.startswith('.'):
                    items.append(item)
            
            items.sort(key=str.lower)
            
            for item in items:
                full_path = os.path.join(path, item)
                
                # Check if excluded
                if self.is_excluded(full_path):
                    status = "Excluded"
                else:
                    # Get real sync status from Dropbox
                    sync_status = self.get_file_status(full_path)
                    status = sync_status if sync_status else "Unknown"
                
                # Get size if cached
                size = self.get_folder_size(full_path)
                size_str = self.format_size(size) if size else ""
                
                # Add to tree
                item_id = self.tree.insert('', tk.END, text=item, 
                                          values=(size_str, status))
                
                # Color excluded items differently
                if status == "Excluded":
                    self.tree.item(item_id, tags=('excluded',))
            
            # Configure tag colors
            self.tree.tag_configure('excluded', foreground='gray')
                
        except PermissionError:
            messagebox.showerror("Error", "Permission denied accessing directory")
        except Exception as e:
            messagebox.showerror("Error", f"Error loading directory: {e}")
        
        # Apply filter if any
        self.filter_tree()

    def filter_tree(self):
        """Filter tree items based on search"""
        search_term = self.search_var.get().lower()
        
        if not search_term:
            # Show all items
            for item in self.tree.get_children():
                self.tree.reattach(item, '', tk.END)
            return
        
        # Hide items that don't match
        for item in self.tree.get_children():
            text = self.tree.item(item)['text'].lower()
            if search_term in text:
                self.tree.reattach(item, '', tk.END)
            else:
                self.tree.detach(item)

    def on_tree_select(self, event):
        """Update info label when selection changes"""
        selection = self.tree.selection()
        if selection:
            count = len(selection)
            self.info_label.config(text=f"{count} folder{'s' if count != 1 else ''} selected")
        else:
            self.info_label.config(text="")

    def go_up(self):
        """Navigate to parent directory"""
        parent = os.path.dirname(self.current_dir)
        if parent.startswith(self.dropbox_path):
            self.load_directory(parent)
        else:
            messagebox.showinfo("Info", "Already at Dropbox root")

    def go_home(self):
        """Navigate to Dropbox root"""
        self.load_directory(self.dropbox_path)

    def on_double_click(self, event):
        """Handle double-click on directory"""
        selection = self.tree.selection()
        if selection:
            item = selection[0]
            folder_name = self.tree.item(item)['text']
            new_path = os.path.join(self.current_dir, folder_name)
            self.load_directory(new_path)

    def exclude_selected(self):
        """Exclude selected directories from syncing"""
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("Info", "Please select folders to exclude")
            return
        
        # Get paths
        paths_to_exclude = []
        for item in selection:
            folder_name = self.tree.item(item)['text']
            full_path = os.path.join(self.current_dir, folder_name)
            paths_to_exclude.append(full_path)
        
        # Confirm
        folder_list = "\n".join([os.path.basename(p) for p in paths_to_exclude])
        if not messagebox.askyesno("Confirm Exclusion", 
                                   f"Exclude these folders from syncing?\n\n{folder_list}\n\nThis will stop these folders from syncing to this device."):
            return
        
        # Execute exclusion
        try:
            with closing(DropboxCommand(timeout=None)) as dc:
                try:
                    result = dc.ignore_set_add(paths=paths_to_exclude)
                    if result.get("ignored"):
                        excluded_items = [os.path.relpath(p, self.dropbox_path) for p in result["ignored"]]
                        messagebox.showinfo("Success", 
                                          f"Excluded {len(excluded_items)} folder(s)")
                        self.load_exclusions()
                        self.load_directory()  # Refresh to show new status
                    else:
                        messagebox.showwarning("Warning", "No folders were excluded")
                        
                except DropboxCommand.CommandError as e:
                    messagebox.showerror("Error", f"Couldn't exclude: {e}")
                    
        except DropboxCommand.CouldntConnectError:
            messagebox.showerror("Error", "Dropbox is not running!")

    def include_selected(self):
        """Re-include selected directories for syncing"""
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("Info", "Please select folders to include")
            return
        
        # Get paths
        paths_to_include = []
        for item in selection:
            folder_name = self.tree.item(item)['text']
            full_path = os.path.join(self.current_dir, folder_name)
            paths_to_include.append(full_path)
        
        # Confirm
        folder_list = "\n".join([os.path.basename(p) for p in paths_to_include])
        if not messagebox.askyesno("Confirm Inclusion", 
                                   f"Include these folders in syncing?\n\n{folder_list}\n\nThis will start syncing these folders to this device."):
            return
        
        # Execute inclusion
        try:
            with closing(DropboxCommand(timeout=None)) as dc:
                try:
                    result = dc.ignore_set_remove(paths=paths_to_include)
                    removed = result.get("removed", [])
                    unrecognized = result.get("unrecognized", [])
                    
                    if removed:
                        included_items = [os.path.relpath(p, self.dropbox_path) for p in removed]
                        msg = f"Included {len(included_items)} folder(s)"
                        
                        if unrecognized:
                            unrecognized_items = [os.path.relpath(p, self.dropbox_path) for p in unrecognized]
                            msg += f"\n\nNote: {len(unrecognized_items)} folder(s) were not in the exclusion list:"
                            msg += "\n" + "\n".join(unrecognized_items[:5])
                            if len(unrecognized_items) > 5:
                                msg += f"\n... and {len(unrecognized_items) - 5} more"
                        
                        messagebox.showinfo("Success", msg)
                        self.load_exclusions()
                        self.load_directory()  # Refresh to show new status
                        
                    elif unrecognized:
                        unrecognized_items = [os.path.relpath(p, self.dropbox_path) for p in unrecognized]
                        msg = f"No folders were included.\n\nThe following {len(unrecognized_items)} folder(s) were not in the exclusion list:"
                        msg += "\n" + "\n".join(unrecognized_items[:10])
                        if len(unrecognized_items) > 10:
                            msg += f"\n... and {len(unrecognized_items) - 10} more"
                        messagebox.showinfo("Info", msg)
                    else:
                        messagebox.showwarning("Warning", "No folders were included")
                        
                except DropboxCommand.CommandError as e:
                    messagebox.showerror("Error", f"Couldn't include: {e}")
                    
        except DropboxCommand.CouldntConnectError:
            messagebox.showerror("Error", "Dropbox is not running!")

    def remove_from_exclusions(self):
        """Remove selected items from exclusion list"""
        selection = self.excluded_listbox.curselection()
        if not selection:
            messagebox.showinfo("Info", "Please select exclusions to remove")
            return
        
        # Get paths from selection
        paths_to_include = []
        for idx in selection:
            relative_path = self.excluded_listbox.get(idx)
            if relative_path != "(No exclusions)" and relative_path != "(Dropbox not running)":
                full_path = os.path.join(self.dropbox_path, relative_path)
                paths_to_include.append(full_path)
        
        if not paths_to_include:
            return
        
        # Confirm
        if not messagebox.askyesno("Confirm", 
                                   f"Remove {len(paths_to_include)} item(s) from exclusions?\n\nThis will start syncing these folders."):
            return
        
        # Execute
        try:
            with closing(DropboxCommand(timeout=None)) as dc:
                try:
                    result = dc.ignore_set_remove(paths=paths_to_include)
                    removed = result.get("removed", [])
                    unrecognized = result.get("unrecognized", [])
                    
                    if removed:
                        removed_items = [os.path.relpath(p, self.dropbox_path) for p in removed]
                        msg = f"Removed {len(removed_items)} exclusion(s)"
                        
                        if unrecognized:
                            unrecognized_items = [os.path.relpath(p, self.dropbox_path) for p in unrecognized]
                            msg += f"\n\nNote: {len(unrecognized_items)} folder(s) were not in the exclusion list:"
                            msg += "\n" + "\n".join(unrecognized_items[:5])
                            if len(unrecognized_items) > 5:
                                msg += f"\n... and {len(unrecognized_items) - 5} more"
                        
                        messagebox.showinfo("Success", msg)
                        self.load_exclusions()
                        self.load_directory()
                        
                    elif unrecognized:
                        unrecognized_items = [os.path.relpath(p, self.dropbox_path) for p in unrecognized]
                        msg = f"No exclusions were removed.\n\nThe following {len(unrecognized_items)} folder(s) were not in the exclusion list:"
                        msg += "\n" + "\n".join(unrecognized_items[:10])
                        if len(unrecognized_items) > 10:
                            msg += f"\n... and {len(unrecognized_items) - 10} more"
                        messagebox.showinfo("Info", msg)
                    else:
                        messagebox.showwarning("Warning", "No exclusions were removed")
                        
                except DropboxCommand.CommandError as e:
                    messagebox.showerror("Error", f"Error: {e}")
                    
        except DropboxCommand.CouldntConnectError:
            messagebox.showerror("Error", "Dropbox is not running!")

    def copy_exclusion_list(self):
        """Copy exclusion list to clipboard"""
        exclusions = []
        for i in range(self.excluded_listbox.size()):
            item = self.excluded_listbox.get(i)
            if item not in ["(No exclusions)", "(Dropbox not running)"]:
                exclusions.append(item)
        
        if exclusions:
            text = "\n".join(exclusions)
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            messagebox.showinfo("Success", f"Copied {len(exclusions)} exclusions to clipboard")
        else:
            messagebox.showinfo("Info", "No exclusions to copy")

    def start_dropbox(self):
        """Start Dropbox daemon"""
        dropboxd_path = os.path.expanduser("~/.dropbox-dist/dropboxd")
        
        if not os.path.exists(dropboxd_path):
            messagebox.showerror("Error", "Dropbox daemon not installed at ~/.dropbox-dist/dropboxd")
            return
        
        try:
            subprocess.Popen([dropboxd_path], 
                           preexec_fn=os.setsid,
                           cwd=os.path.expanduser("~"),
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL,
                           close_fds=True)
            
            # Wait a bit for startup
            self.update_status("Starting Dropbox...", "blue")
            self.root.after(2000, self.check_after_start)
                
        except Exception as e:
            messagebox.showerror("Error", f"Failed to start Dropbox: {e}")

    def check_after_start(self):
        """Check status after attempting to start"""
        if self.check_dropbox_status():
            messagebox.showinfo("Success", "Dropbox started successfully")
        else:
            messagebox.showwarning("Warning", "Dropbox may still be starting...")

    def stop_dropbox(self):
        """Stop Dropbox daemon"""
        try:
            with closing(DropboxCommand()) as dc:
                dc.tray_action_hard_exit()
                time.sleep(1)
                self.check_dropbox_status()
                messagebox.showinfo("Success", "Dropbox stopped")
                
        except DropboxCommand.CouldntConnectError:
            messagebox.showwarning("Warning", "Dropbox is not running")
        except Exception as e:
            messagebox.showerror("Error", f"Error stopping Dropbox: {e}")

    def start_auto_refresh(self):
        """Start the auto-refresh timer"""
        if self.auto_refresh_enabled.get() and self.auto_refresh_timer is None:
            self.auto_refresh_timer = self.root.after(
                self.auto_refresh_interval * 1000, 
                self.auto_refresh_callback
            )
    
    def stop_auto_refresh(self):
        """Stop the auto-refresh timer"""
        if self.auto_refresh_timer:
            self.root.after_cancel(self.auto_refresh_timer)
            self.auto_refresh_timer = None
    
    def auto_refresh_callback(self):
        """Auto-refresh callback - updates status only"""
        self.check_dropbox_status()
        # Schedule next refresh
        if self.auto_refresh_enabled.get():
            self.auto_refresh_timer = self.root.after(
                self.auto_refresh_interval * 1000,
                self.auto_refresh_callback
            )
        else:
            self.auto_refresh_timer = None
    
    def update_refresh_interval(self):
        """Update the refresh interval from spinbox"""
        try:
            new_interval = int(self.refresh_interval_var.get())
            if 10 <= new_interval <= 300:
                self.auto_refresh_interval = new_interval
                # Restart timer with new interval if running
                if self.auto_refresh_timer:
                    self.stop_auto_refresh()
                    self.start_auto_refresh()
        except ValueError:
            # Reset to current value if invalid
            self.refresh_interval_var.set(str(self.auto_refresh_interval))
    
    def toggle_auto_refresh(self):
        """Toggle auto-refresh on/off"""
        if self.auto_refresh_enabled.get():
            self.start_auto_refresh()
        else:
            self.stop_auto_refresh()

    def show_about(self):
        """Show About dialog"""
        about_text = """
        <h2>Dropbox GUI Manager - Enhanced Edition</h2>
        <p><b>Version:</b> 1.0</p>
        <p><b>Author:</b> Chuck Finch</p>
        <p><b>Company:</b> Fragillidae Software</p>
        <p><b>Email:</b> info@fragillidaesoftware.com</p>
        <br>
        <p>A comprehensive GUI for managing Dropbox with folder size display,
        exclusion management, and automatic status updates.</p>
        <br>
        <p><b>Features:</b></p>
        <ul>
            <li>Real-time Dropbox status monitoring</li>
            <li>Folder exclusion/inclusion management</li>
            <li>Directory browsing with size calculation</li>
            <li>Auto-refresh with configurable intervals</li>
            <li>Start/stop Dropbox daemon control</li>
        </ul>
        <br>
        <p><b>License:</b> MIT License</p>
        <p>© 2025 Fragillidae Software</p>
        """
        
        # Create About dialog
        about_dialog = tk.Toplevel(self.root)
        about_dialog.title("About Dropbox GUI Manager")
        about_dialog.geometry("500x400")
        about_dialog.resizable(False, False)
        about_dialog.transient(self.root)
        about_dialog.grab_set()
        
        # Center the dialog
        about_dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - about_dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - about_dialog.winfo_height()) // 2
        about_dialog.geometry(f"+{x}+{y}")
        
        # Create scrolled text widget for about content
        text_widget = scrolledtext.ScrolledText(about_dialog, wrap=tk.WORD, 
                                               width=60, height=20, 
                                               font=('TkDefaultFont', 10))
        text_widget.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        # Insert HTML-like content (convert to plain text)
        plain_text = about_text.replace('<h2>', '').replace('</h2>', '\n')
        plain_text = plain_text.replace('<p><b>', '').replace('</b>', ':')
        plain_text = plain_text.replace('<p>', '').replace('</p>', '\n')
        plain_text = plain_text.replace('<br>', '\n')
        plain_text = plain_text.replace('<ul>', '').replace('</ul>', '')
        plain_text = plain_text.replace('<li>', '• ').replace('</li>', '\n')
        
        text_widget.insert(tk.END, plain_text.strip())
        text_widget.config(state=tk.DISABLED)
        
        # Close button
        close_button = ttk.Button(about_dialog, text="Close", 
                                 command=about_dialog.destroy)
        close_button.pack(pady=10)


def main():
    root = tk.Tk()
    app = DropboxGUIEnhanced(root)
    root.mainloop()


if __name__ == "__main__":
    main()
