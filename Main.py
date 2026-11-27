"""
app.py - thin Tkinter UI layer. All logic lives in engine.py.
Run:  python app.py
"""
import tkinter as tk
from tkinter import ttk
from Engine import Simulator, DEFAULT_WORKLOAD, STORY

COLORS = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#b07aa1", "#76b7b2"]
CELL = 34


class Main(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("BUTCHER SHOP/MINI OS")
        self.geometry("900x640")
        self.sim = Simulator(DEFAULT_WORKLOAD)
        self.running = False
        self.story_view = False
        self._build()
        self.refresh()

    # ------------------------------------------------------------ layout
    def _build(self):
        top = ttk.Frame(self, padding=6)
        top.pack(fill="x")
        self.algo = tk.StringVar(value="FCFS")
        ttk.Combobox(top, textvariable=self.algo, values=["FCFS", "SJF", "RR", "Priority"],
                     width=9, state="readonly").pack(side="left")
        self.algo.trace_add("write", lambda *a: self._settings())
        ttk.Label(top, text=" Quantum:").pack(side="left")
        self.quantum = tk.IntVar(value=2)
        ttk.Spinbox(top, from_=1, to=10, width=3, textvariable=self.quantum,
                    command=self._settings).pack(side="left")
        for text, cmd in [("Start", self.start), ("Pause", self.pause),
                          ("Step", self.step), ("Reset", self.reset)]:
            ttk.Button(top, text=text, command=cmd, width=7).pack(side="left", padx=2)
        self.view_btn = ttk.Button(top, text="Switch to Story View", command=self.toggle_view)
        self.view_btn.pack(side="left", padx=8)
        self.mode_lbl = tk.Label(top, text="KERNEL", width=9, fg="white", font=("Arial", 10, "bold"))
        self.mode_lbl.pack(side="right")

        self.header = ttk.Label(self, font=("Arial", 11, "bold"), padding=6)
        self.header.pack(anchor="w")

        # Process table
        self.tree = ttk.Treeview(self, height=5, show="headings",
                                 columns=("id", "state", "pri", "burst", "rem", "pc"))
        self.tree.pack(fill="x", padx=6)

        self.queue_lbl = ttk.Label(self, padding=6)
        self.queue_lbl.pack(anchor="w")

        # Gantt chart
        self.canvas = tk.Canvas(self, height=70, bg="white", highlightthickness=1)
        self.canvas.pack(fill="x", padx=6)

        # Time Machine slider
        tm = ttk.Frame(self, padding=6)
        tm.pack(fill="x")
        ttk.Label(tm, text="Time Machine:").pack(side="left")
        self.slider = ttk.Scale(tm, from_=0, to=0, command=self._slider_moved)
        self.slider.pack(side="left", fill="x", expand=True, padx=6)
        self._slider_lock = False

        self.stats_lbl = ttk.Label(self, padding=6)
        self.stats_lbl.pack(anchor="w")

        # Kernel log (click a line to see "Why?")
        self.logbox = tk.Listbox(self, height=9, font=("Consolas", 9))
        self.logbox.pack(fill="both", expand=True, padx=6)
        self.logbox.bind("<<ListboxSelect>>", self._why)
        self.why_lbl = tk.Label(self, text="Click a log line to see WHY.", anchor="w",
                                justify="left", wraplength=860, bg="#fff8dc", padx=6, pady=6)
        self.why_lbl.pack(fill="x", padx=6, pady=6)

    # ------------------------------------------------------------ actions
    def _settings(self):
        self.sim.algo = self.algo.get()
        try:
            self.sim.quantum = max(1, int(self.quantum.get()))
        except (tk.TclError, ValueError):
            pass

    def start(self):
        if not self.running:
            self.running = True
            self._tick()

    def pause(self):
        self.running = False

    def _tick(self):
        """Runs ONE tick then schedules the next with after(): the UI never freezes (Q5)."""
        if self.running:
            more = self.sim.step()
            self.refresh()
            if more:
                self.after(500, self._tick)
            else:
                self.running = False

    def step(self):
        self.running = False
        self.sim.step()
        self.refresh()

    def reset(self):
        self.running = False
        self.sim.reset()
        self.refresh()

    def toggle_view(self):
        self.story_view = not self.story_view
        self.view_btn.config(text="Switch to OS View" if self.story_view else "Switch to Story View")
        self.refresh()

    def _slider_moved(self, value):
        if self._slider_lock:
            return
        self.running = False
        self.sim.goto(int(float(value)))
        self.refresh()

    def _why(self, _event):
        sel = self.logbox.curselection()
        if sel:
            self.why_lbl.config(text="WHY? " + (self.sim.log[sel[0]]["why"] or "(no decision here)"))

    # ------------------------------------------------------------ drawing
    def refresh(self):
        s, story = self.sim, self.story_view
        self.mode_lbl.config(text=s.mode + " MODE", bg="#c0392b" if s.mode == "KERNEL" else "#27ae60")
        self.header.config(text=(f"{STORY['scenario']} - Story View" if story
                                 else "Mini-OS Simulator - OS View") + f"   |   Time = {s.time}")

        # table columns change with the view
        cols = (["Customer", "Status", "Priority", "Cutting time", "Time left", "Progress"] if story
                else ["PID", "State", "Priority", "Burst", "Remaining", "PC reg"])
        for c, name in zip(self.tree["columns"], cols):
            self.tree.heading(c, text=name)
            self.tree.column(c, width=120, anchor="center")
        self.tree.delete(*self.tree.get_children())
        for p in s.procs:
            state = STORY["states"][p.state] if story else p.state
            self.tree.insert("", "end", values=(p.name if story else f"P{p.pid}", state,
                                                p.priority, p.burst, p.remaining, p.registers["PC"]))

        names = [(p.name if story else f"P{p.pid}") for p in s.ready]
        label = STORY["Ready queue"] if story else "Ready queue"
        self.queue_lbl.config(text=f"{label}: " + (" -> ".join(names) if names else "(empty)"))

        # Gantt chart
        self.canvas.delete("all")
        for i, pid in enumerate(s.gantt):
            x = 5 + i * CELL
            color = COLORS[(pid - 1) % len(COLORS)] if pid else "#dddddd"
            self.canvas.create_rectangle(x, 10, x + CELL, 40, fill=color, outline="white")
            txt = "-" if pid is None else (s.procs[pid - 1].name[:3] if story else f"P{pid}")
            self.canvas.create_text(x + CELL / 2, 25, text=txt, fill="white")
            self.canvas.create_text(x, 52, text=str(i), font=("Arial", 8))
        self.canvas.config(scrollregion=(0, 0, 10 + len(s.gantt) * CELL, 70))

        # Time Machine slider range
        self._slider_lock = True
        self.slider.config(to=max(1, s.time))
        self.slider.set(s.time)
        self._slider_lock = False

        st = s.stats()
        self.stats_lbl.config(text=f"Avg waiting: {st['wait']:.2f}   Avg turnaround: "
                                   f"{st['turnaround']:.2f}   Avg response: {st['response']:.2f}   "
                                   f"Context switches: {s.ctx_switches}   Syscalls: {s.syscalls}")

        # Kernel log
        self.logbox.delete(0, "end")
        for e in s.log:
            self.logbox.insert("end", f"[t={e['t']}] {e['mode']:6} {e['story'] if story else e['os']}")
        self.logbox.see("end")


if __name__ == "__main__":
    Main().mainloop()