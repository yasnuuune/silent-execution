# Silent Execution

A lab that replays a ransomware incident. A working Python calculator is the front. Behind it, a dashboard replays the attack, compares three defenses (one of them learned with logistic regression), measures them on hundreds of scenarios, and has a sealed journal checked by an independent auditor.

Pure Python, no dependencies. Everything is fictional and stays in memory.

![Interface during a simulation](docs/interface.png)

Mini-project P4, Computer Security, 3LI, ESSTHS, 2026/2027. Individual work.

## In short

1. You do a calculation and press `=`. The result is correct, but a fake malicious program starts behind it: this is a simulated Trojan horse.
2. It "reads" a made-up browser profile, then "blocks" made-up files.
3. A defense watches the events. If it recognizes an attack, it isolates the machine and further attempts are denied.
4. The files are restored. An independent auditor reads the journal to establish what really happened.

The central idea: an attempt is not an effect. Blocking the same file twice makes only one file unavailable.

## What the program does not do

It reads no real browser, opens no personal file and contains no encryption code. "Blocking" a file changes one word in a Python dictionary (`registry.py`). The profile, accounts and files are invented, with reserved `.example` domains. The program only writes a file when you ask for it: an exported journal or a sealing key.

## Install and run

You need Python 3.10 or newer. There is nothing else to install.

```
git clone https://github.com/yasnuuune/silent-execution.git
cd silent-execution
python -m silent_execution
```

On Windows, if `python` is not recognized, use `py -m silent_execution`. The interface opens in your browser at `http://127.0.0.1:8765/`. It can only be reached from your own machine.

## Reproduce the demo

1. Choose "Flash attack", leave the defense on "None" and enter your prediction.
2. Type a calculation, for example `12.5 × 4`, then press `=`.
3. The result `50` appears and the simulation starts. Expected result: 13 attempts, 12 files blocked at peak, 0 at the end.
4. Choose the advanced defense and press `=` again. Expected result: 13 attempts, 4 files blocked, machine isolated at 8 s.
5. In the audit, check the claim "13 files", then compare "Forge as a beginner" with "Forge as an expert".
6. Run the "Legitimate backup" and "Patient attack" scenarios to see where the simple defense gets it wrong.
7. At the bottom of the page, run the benchmark.

To discover the project or present it, set the speed to "Step by step": every event is explained, and you move on when you want.

Everything also works from the command line. With `--start`, two replays produce exactly the same journal, fingerprints included.

```
python -m silent_execution replay scenarios/01_flash_attack.json --defense advanced
python -m silent_execution replay scenarios/03_double_attempt.json --start 2026-12-28T10:00:00+01:00 --export journal.json
python -m silent_execution audit journal.json --claim 2
python -m silent_execution benchmark --count 300 --seed 2026
```

To seal a journal and check its seal later:

```
python -m silent_execution create-key secret.key
python -m silent_execution replay scenarios/01_flash_attack.json --key secret.key --export journal.json
python -m silent_execution audit journal.json --key secret.key
```

Without `--key`, the interface creates a key each time it starts, so its seals can only be checked until the program is closed.

## Scenarios included

| File | What it shows | None | Simple | Advanced | Learned |
|---|---|---|---|---|---|
| `01_flash_attack.json` | Full profile, 12 files targeted in a burst, F03 targeted twice | 12 blocked | 4 | 4 | 6 |
| `02_slow_attack.json` | Cookies missing, a decoy file in place | 6 blocked | 3 | 3 | 3 |
| `03_double_attempt.json` | Official test case: F01 blocked twice, then restored | 1 blocked | 1 | 1 | 1 |
| `04_legitimate_backup.json` | Normal activity that must not be interrupted | | wrongly cut off | left alone | left alone |
| `05_patient_attack.json` | One file every 15 s, no decoy | 10 blocked | 10 | 5 | 6 |

Exported journals are available in `examples/`.

### Load an unseen scenario

Use "Import…" in the interface, or pass the file to the `replay` command.

```json
{
  "id": "unseen",
  "title": "My scenario",
  "profile": { "credentials": [{ "id": "ID-01" }], "history": [] },
  "files": [{ "id": "F01", "name": "notes.txt" }, { "id": "F02", "decoy": true }],
  "steps": [
    { "t": 0, "action": "read_profile" },
    { "t": 3, "action": "block", "target": "F01" },
    { "t": 9, "action": "restore", "target": "*" }
  ]
}
```

- `t` is in seconds from the start. The actions are `read_profile`, `block` and `restore`. The target `*` means every file.
- The profile categories are `credentials`, `cookies` and `history`. A category left out of `profile` is reported as "missing". An empty list counts 0 entries. These are two different results.
- `detection` is optional: `{ "burst_threshold": 3, "window_s": 10, "accumulation_threshold": 3, "hold_s": 20 }`.
- `kind` is optional: `attack` (default) or `legitimate`. The detectors never read this field.

## Official test case

A single file F01, two block attempts, then a restore.

| Event | Action | State of F01 | Unavailable files | Real change |
|---|---|---|---|---|
| E0001 | start | available | 0 | |
| E0002 | block F01 | blocked | 1 | yes |
| E0003 | block F01 | blocked | 1 | no |
| E0004 | restore F01 | available | 0 | yes |

**Result to audit: "two block attempts made two files unavailable".** This is false. The journal contains two attempts (E0002 and E0003), but E0003 says "blocked" both before and after: nothing changed. Only one distinct file became unavailable. E0004 proves the return to the initial state, "available".

### Terms used in the assignment

The assignment is in French. These are the matching terms:

| Assignment | This project |
|---|---|
| disponible, bloqué | available, blocked |
| restauration | restore |
| identifiants, cookies, historique | credentials, cookies, history |
| journal : heure, action, identifiant fictif, résultat | journal: `time`, `action`, `target`, `result` |

## The three defenses

| Rule | Fires when | Effect | Simple | Advanced | Learned |
|---|---|---|---|---|---|
| DECOY | a trap file is targeted | isolates | yes | yes | yes |
| BURST | too many distinct files are blocked within 10 s | isolates | every block | only files not yet released | no |
| ACCUMULATION | too many files stay blocked for 20 s or more | isolates | no | yes | no |
| RISK | the model estimates the attack risk at 90% or more | isolates | no | no | yes |
| PROFILE | credentials and cookies are read in quick succession | alerts | yes | yes | yes |

The idea behind the advanced defense: a backup blocks a file and then releases it, while ransomware releases nothing.

### The learned defense

It is a logistic regression written without any library. At every block, `behavior.py` sums up the situation in five numbers. Each number is multiplied by a weight, and the total is converted into an attack probability. The weights are found by gradient descent on 600 generated scenarios.

| What it observes | Learned weight |
|---|---|
| Files blocked right now | +7.0 |
| Files blocked within 10 s | -0.4 |
| Share of files released | -8.2 |
| How long files have been blocked | -0.4 |
| Share of all files already affected | +0.8 |

The model found the idea of the advanced defense on its own: holding files raises the risk, releasing them lowers it.

The scenarios are split into three sets drawn with different seeds: 600 to learn the weights, 600 to choose the threshold (the one that loses the fewest files with at most 5% false alarms), and those of the benchmark to grade the result. The benchmark rejects the seeds reserved for training. To train again: `python -m silent_execution train`.

### Benchmark results

300 generated scenarios (150 attacks, 150 legitimate activities), seed 2026.

![Trade-off between files lost and false alarms](docs/benchmark.png)

Each point is one setting. Lower and further left is better.

| Defense | Setting | Attacks detected | False alarms | Files lost |
|---|---|---|---|---|
| Simple | threshold 3 | 77% | 67% | 50% |
| Advanced | threshold 3 | 100% | 37% | 30% |
| Advanced | threshold 6 | 97% | 0% | 51% |
| Learned | risk 90% | 100% | 1% | 45% |

**Reading the results.** Compared with the advanced defense at threshold 3, the learned defense removes almost all false alarms, but it waits longer and loses more files. The fairest comparison is with threshold 6, where false alarms are close: the learned defense then loses 45% of the files instead of 51%. The gain is real, but modest.

**Its weak point.** A "disguised attack", left out of training, blocks and releases bait files to imitate a backup. The learned defense detects only 68% of these attacks, against 94% for the advanced defense at threshold 3. It learned that releasing files is reassuring, and the attacker exploits that idea. A model is only as good as its examples: in practice, it should be combined with rules.

## Code organization

| File | Role |
|---|---|
| `calculator.py` | Evaluates calculations from a syntax tree, without `eval()` |
| `scenario.py` | Reads and validates JSON scenarios |
| `registry.py` | Keeps the state of the fictional files in memory |
| `journal.py` | Writes the events, chains them with SHA-256 and seals them with HMAC |
| `detection.py` | Contains the three detectors |
| `behavior.py`, `model.json` | Measure the behavior and compute the risk for the learned defense |
| `training.py` | Trains that model and chooses its threshold |
| `engine.py` | Replays the steps and connects the previous modules |
| `audit.py` | Rebuilds the incident from the journal alone |
| `benchmark.py` | Generates the benchmark scenarios and measures the defenses |
| `forgery.py` | Simulates the two forgers |
| `server.py`, `web/` | Local interface |

### Key decisions

- **The `=` key starts the simulation.** In a real attack, the user thinks they are only calculating. Here, a line under the keys announces it, so the simulation still starts on demand. An invalid calculation does not start it.
- **Count states, not attempts.** The number of unavailable files is recomputed from the registry, where each id appears only once. A second attempt therefore cannot inflate it.
- **A separate auditor.** `audit.py` imports neither the engine nor the registry. If the engine gets a counter wrong, the audit contradicts it.
- **An alert does not always isolate.** Reading credentials and cookies is suspicious, but a legitimate browser does it too. The PROFILE rule only alerts. The other rules isolate.
- **A chain and a seal.** The chain shows which line changed, but an expert can recompute it. The HMAC seal depends on a secret key: it reveals an expert forgery, without saying where it is.

## Limits

- **The seal is worth what the key is worth.** An attacker who steals it can seal a fake journal. In a real system, it would be kept on another machine.
- **The benchmark is synthetic.** I chose the rhythms of the attacks and of the legitimate activity. The percentages compare the defenses with each other, they do not predict how well they would work against real ransomware.
- **The ACCUMULATION rule waits for a new block before it is evaluated again.** It has no timer of its own.
- **Timestamps are simulated.** The time of each event is the start time plus `t`. The animation is sped up.

## Tests

```
python -m unittest
```

The tests cover the calculator, the official test case, the three defenses, the seal and the forged journals, the benchmark, invalid scenarios, the command line and the local server.

## Outside help

This project was made with the help of Claude, an AI by Anthropic: architecture choices, code, tests, interface, benchmark, learned defense and the first version of this README.

Fonts included under the SIL OFL license: Schibsted Grotesk and Spline Sans Mono (`silent_execution/web/fonts/`). Techniques cited: [MITRE ATT&CK](https://attack.mitre.org/).
