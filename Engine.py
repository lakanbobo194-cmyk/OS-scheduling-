"""
engine.py - the "kernel" of the mini-OS simulator. Pure Python, NO UI code.

Key design idea: the simulation advances ONE TICK at a time, and before every
tick we save a snapshot of the whole state. That single decision gives us:
  - Step button      -> run one tick
  - Time Machine     -> restore an old snapshot
  - "Why?" explainer -> every scheduling decision stores its reason in the log
"""
import copy
from dataclasses import dataclass, field

# The 5-state process life cycle
NEW, READY, RUNNING, WAITING, TERMINATED = "NEW", "READY", "RUNNING", "WAITING", "TERMINATED"

# Story <-> OS mapping (Scenario Skin). Replace with your own reserved scenario.
STORY = {
    "scenario": "Butcher Shop",
    "Process": "Customer order",
    "CPU": "Butcher",
    "Ready queue": "Ticket line",
    "Quantum": "Minutes per order turn",
    "Context switch": "Butcher switches to another order",
    "Terminate": "Order handed over",
    "states": {NEW: "Entering shop", READY: "Holding ticket", RUNNING: "Being cut",
               WAITING: "Waiting for scale", TERMINATED: "Order done"},
    # words used in the story-view kernel log
    "create": "takes a ticket and joins the line",
    "start": "Butcher starts cutting",
    "served": "order is packed and handed over",
    "preempt": "turn is over, back of the ticket line",
}


@dataclass
class PCB:
    """Process Control Block: everything the kernel knows about a process."""
    pid: int
    name: str            # story name (the customer)
    arrival: int
    burst: int
    priority: int        # lower number = higher priority
    remaining: int = 0
    state: str = NEW
    first_run: int = None
    finish: int = None
    registers: dict = field(default_factory=lambda: {"PC": 0, "SP": 0x1000})

    def __post_init__(self):
        self.remaining = self.burst


class Simulator:
    # These are settings, not simulation state, so they are NOT rewound by the Time Machine
    SETTINGS = {"algo", "quantum", "history"}

    def __init__(self, workload, algo="FCFS", quantum=2):
        self.workload = workload      # list of (name, arrival, burst, priority)
        self.algo = algo
        self.quantum = quantum
        self.reset()

    # ---------------------------------------------------------- setup
    def reset(self):
        self.procs = [PCB(i + 1, *w) for i, w in enumerate(self.workload)]
        self.time = 0
        self.ready = []          # list of PCBs (the ready queue)
        self.running = None      # PCB or None
        self.q_used = 0          # ticks used of current quantum
        self.gantt = []          # one entry per tick: pid or None (idle)
        self.log = []            # kernel log
        self.mode = "KERNEL"     # "KERNEL" or "USER" (mode indicator)
        self.history = []        # snapshots for the Time Machine
        self.syscalls = 0
        self.ctx_switches = 0

    def done(self):
        return all(p.state == TERMINATED for p in self.procs)

    # ---------------------------------------------------------- logging
    def _log(self, os_text, story_text, why=""):
        self.log.append({"t": self.time, "mode": self.mode,
                         "os": os_text, "story": story_text, "why": why})

    # ---------------------------------------------------------- scheduler
    def _pick(self):
        """Choose the next process. Returns (pcb, plain-language reason)."""
        names = ", ".join(p.name for p in self.ready)
        if self.algo == "FCFS":
            p = self.ready[0]
            return p, f"FCFS: {p.name} has been waiting the longest (first come, first served). Ready: {names}."
        if self.algo == "RR":
            p = self.ready[0]
            return p, f"Round Robin: {p.name} is at the front of the line; everyone gets a turn of {self.quantum} ticks. Ready: {names}."
        if self.algo == "SJF":
            p = min(self.ready, key=lambda x: (x.remaining, x.arrival))
            return p, f"SJF: {p.name} has the shortest job ({p.remaining} left) among: {names}."
        if self.algo == "Priority":
            p = min(self.ready, key=lambda x: (x.priority, x.arrival))
            return p, f"Priority: {p.name} has the best priority ({p.priority}; lower = more important) among: {names}."
        raise ValueError(self.algo)

    def _dispatch(self):
        p, why = self._pick()
        self.ready.remove(p)
        p.state = RUNNING
        if p.first_run is None:
            p.first_run = self.time
        self.running, self.q_used = p, 0
        self.ctx_switches += 1
        self._log(f"Context switch -> P{p.pid} dispatched (READY->RUNNING)",
                  f"{STORY['start']} {p.name}'s order", why)

    # ---------------------------------------------------------- one tick
    def step(self):
        if self.done():
            return False
        self.history.append(self._snap())          # save state BEFORE the tick
        self.mode = "KERNEL"

        # 1. Admit arrivals  (system call: create_process)
        for p in self.procs:
            if p.state == NEW and p.arrival <= self.time:
                p.state = READY
                self.ready.append(p)
                self.syscalls += 1
                self._log(f"syscall create_process() -> P{p.pid} NEW->READY",
                          f"{p.name} {STORY['create']}",
                          f"{p.name} arrived at t={p.arrival}, so the kernel created its PCB.")

        # 2. Finished?  (system call: terminate)
        r = self.running
        if r and r.remaining == 0:
            r.state, r.finish = TERMINATED, self.time
            self.syscalls += 1
            self._log(f"syscall terminate() -> P{r.pid} RUNNING->TERMINATED",
                      f"{r.name}'s {STORY['served']}", "Remaining time reached 0.")
            self.running = None
            if self.done():              # everything finished: no extra idle tick
                return False

        # 3. Round Robin quantum expired?  (preempt + context switch)
        r = self.running
        if r and self.algo == "RR" and self.q_used >= self.quantum:
            r.state = READY
            self.ready.append(r)
            self._log(f"Timer interrupt: quantum expired, P{r.pid} RUNNING->READY",
                      f"{r.name}'s {STORY['preempt']}",
                      f"P{r.pid} used its {self.quantum}-tick quantum but still needs {r.remaining}.")
            self.running = None

        # 4. Pick someone if CPU is free
        if self.running is None and self.ready:
            self._dispatch()

        # 5. Execute one tick in USER mode
        r = self.running
        if r:
            self.mode = "USER"
            r.remaining -= 1
            r.registers["PC"] += 1
            self.q_used += 1
            self.gantt.append(r.pid)
        else:
            self.gantt.append(None)
        self.time += 1
        return True

    # ---------------------------------------------------------- time machine
    def _snap(self):
        return copy.deepcopy({k: v for k, v in self.__dict__.items() if k not in self.SETTINGS})

    def goto(self, t):
        """Rewind to time t (0 <= t < current time)."""
        if 0 <= t < len(self.history):
            snap = self.history[t]
            self.history = self.history[:t]
            self.__dict__.update(copy.deepcopy(snap))

    # ---------------------------------------------------------- metrics
    def stats(self):
        fin = [p for p in self.procs if p.state == TERMINATED]
        if not fin:
            return {"wait": 0, "turnaround": 0, "response": 0}
        n = len(fin)
        return {
            "wait": sum(p.finish - p.arrival - p.burst for p in fin) / n,
            "turnaround": sum(p.finish - p.arrival for p in fin) / n,
            "response": sum(p.first_run - p.arrival for p in fin) / n,
        }


DEFAULT_WORKLOAD = [  # (name, arrival, burst, priority)
    ("Mang Tonyo", 0, 5, 2), ("Aling Rosa", 1, 3, 1), ("Kuya Jun", 2, 8, 4), ("Ate Liza", 3, 2, 3),
]

if __name__ == "__main__":   # quick headless test
    for algo in ("FCFS", "SJF", "RR", "Priority"):
        s = Simulator(DEFAULT_WORKLOAD, algo, quantum=2)
        while s.step():
            pass
        print(algo, "gantt:", s.gantt, {k: round(v, 2) for k, v in s.stats().items()})