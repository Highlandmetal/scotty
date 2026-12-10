# Robotics simulation tools for Scotty: arms, hands and humanoids

Written 9 Dec 2026 as research. Since 10 Dec 2026 the first tool is built: see [What's built](#whats-built). Versions, licences and prices were read on 9 Dec 2026 from the projects' repositories, licence files, PyPI and docs, and from Vast.ai's public offer search.

Marks used below (the same as [sim-tools.md](sim-tools.md)):
- **(est)**: my own estimate, not a measurement.
- **(unverified)**: I could not confirm it from a primary source.

The same two rules as sim-tools.md apply:
- **Rented cost.** "Billed" means the rented machine's price × 1.4.
- **Free/GPL tools.** Scotty calls them as separate programs that the user installs on demand. They are never copied into Scotty's repo or package.

## Summary

**Picks:**
- **Laptop CPU:** MuJoCo 4.1 for anything with contact. Pinocchio 4.1 and Crocoddyl 3.2 for kinematics, torques and humanoid balance.
- **Rented GPU:** MuJoCo Warp 4.1 (through mjlab or MuJoCo Playground) for batch sweeps and RL training. It needs only CUDA, so any Vast card works, from an RTX 4090 to an H100.
- **Keep off rented machines:** Isaac Sim. Its NVIDIA licence forbids renting it or making it available to others.

| Robotics check | Pick (runner-up) | Runs where | Licence OK for rented, paid use? | Rough cost a run (billed) |
|---|---|---|---|---|
| Joint torque, motor and gearbox sizing over a move | **Pinocchio** + TOPP-RA (Drake) | Laptop, under a second | Yes (BSD, MIT) | $0 |
| Reach, workspace, payload at reach | **Pinocchio + Coal** (Drake IK; MoveIt 2 for ROS users) | Laptop, seconds to minutes | Yes (BSD) | $0 |
| Gripper grasp stability | **MuJoCo** shake-and-pull test (Drake hydroelastic) | A few grasps on a laptop. Thousands of grasp poses on a rented GPU (MuJoCo Warp) | Yes (Apache-2.0) | $0 local; about $0.20–0.40 a 10,000-grasp sweep (est) |
| Dexterous hand: fingertip forces, tendon loads | **MuJoCo** (Pinocchio for the statics) | Laptop | Yes | $0 |
| Humanoid standing balance (CoM, ZMP, capture point) | **Pinocchio** + own ZMP preview controller (TSID) | Laptop, seconds | Yes (BSD) | $0 |
| Humanoid walking with whole-body MPC | **Crocoddyl** plans, **MuJoCo** checks (MuJoCo MPC; Drake) | Laptop for one gait. A rented 64-vCPU box for push and terrain sweeps | Yes (BSD-3, Apache-2.0) | $0 local; about $0.25 a 200-case sweep (est) |
| Fall and drop survival | **MuJoCo + FEA**, Highland's drop method (OpenCourant for printed parts) | Laptop; OpenCourant local on Linux or rented | Yes (see sim-tools.md for OpenCourant) | $0; OpenCourant cents a case |
| RL policy training (walking, hand reorientation, pick) | **mjlab** or **MuJoCo Playground** on MuJoCo Warp (Isaac Lab 3 "kit-less" on Newton) | A rented NVIDIA GPU | Yes (Apache-2.0); the motion-data licences are the trap | About $0.80 for a G1 flat-ground walk; $2–9 for rough terrain or motion imitation (est) |
| Sim-to-real robustness of a policy or controller | **MuJoCo Warp** domain-randomised batch (MuJoCo CPU for a few episodes) | A rented GPU; small runs on the laptop | Yes | About $0.20–0.40 (est) |

**Rental prices, 9 Dec 2026.** From Vast.ai's public offer search (`/api/v0/bundles/`): verified hosts, on demand, one GPU, read by me. Vast bills by the second.

| Machine | Cheapest $/h | Median $/h | Billed (median × 1.4) | Offers | Notes |
|---|---|---|---|---|---|
| RTX 4090 (24 GB) | 0.33–0.38 | 0.52 | **$0.73/h** | 63 | Has RT cores, so it can run Isaac Sim |
| RTX 5090 (32 GB) | 0.47 | 0.75 | $1.05/h | 57 | Has RT cores |
| A100 SXM4 | 0.60 | 0.83 | $1.16/h | 19 | No RT cores, so no Isaac Sim (CUDA-only tools are fine) |
| A100 PCIe | 0.35 | 0.85 | $1.19/h | 18 | Same |
| L40S | 0.60 | 0.74 | $1.04/h | 7 | Has RT cores |
| RTX 6000 Ada | 0.60 | 0.64 | $0.90/h | 5 | Has RT cores |
| RTX PRO 6000 WS (96 GB) | 1.08 | 1.54 | $2.16/h | 23 | NVIDIA's "ideal" Isaac Sim card |
| H100 SXM | 2.16 | 2.22 | $3.11/h | 2 | No RT cores. Few verified offers; the H100 NVL was $2.90–3.33/h |
| Hosts with 64 or more vCPU | 0.10 | 0.73 (over the 64 cheapest offers; the API returned no more) | $1.02/h | 64+ | For CPU batch sweeps |

**Rented cost estimates below include about 10 min of boot and install** (pulling the image and the pip wheels) (est). On a 4090 that is about $0.12 billed. Isaac Sim's own image would take far longer, since it is many GB (unverified size).

## What fits where

**Runs fine on a laptop CPU (local):** everything that checks one design.
- Kinematics and dynamics (reach, torque, motor sizing). Pinocchio's inverse dynamics takes microseconds a call, so a 10 s move at 1 kHz is 10,000 calls in well under a second (est).
- One grasp or a few dozen grasps in MuJoCo. A few seconds each (est).
- Standing balance, ZMP and capture point: seconds.
- One whole-body walking plan in Crocoddyl, then a MuJoCo replay: seconds to a few minutes (est).
- Fall and drop studies: Highland already ran 22–24 drops in 10–60 min on the Mac with MuJoCo.
- Evaluating a trained policy for a few episodes: MuJoCo CPU, real time or faster.

**Needs a rented machine:**
- **RL training** needs an NVIDIA GPU and 4,096 or more parallel robots. MuJoCo Warp, mjlab and Newton run on a Mac only on the CPU, which is "for development and debugging" in MuJoCo Warp's own words. In practice no Mac or Windows laptop without an NVIDIA card can train a walking policy.
- **Big sweeps** (thousands of grasp poses, fall directions, randomised pushes, friction, mass or latency). One GPU runs them in minutes. They also parallelise well across a 64-vCPU box when the user's case is CPU-only MuJoCo.
- **Camera-based (pixel) policies** need GPU batch rendering. MuJoCo Warp's ray-traced batch renderer runs on CUDA; OptiX is optional. Isaac Lab's RTX cameras need RT cores, and that path brings in Isaac Sim's licence.

**Dashboard kinds (auto / local / rented)**, next to the existing `airflow`, `airflow_compressible`, `antenna` and `crush`:

| Kind | Tools | Auto rule |
|---|---|---|
| `robot_motion` | arm_torques, arm_reach, hand_forces, humanoid_balance | Always local: under a minute on any laptop. The toggle can be hidden. |
| `grasp` | grasp_check | Local up to about 100 grasps. Rented GPU above that, or when the user asks for a sweep. |
| `balance` | humanoid_walk | Local for one gait. A rented 64-vCPU box for sweeps of 50 cases or more. |
| `fall` | robot_fall | Local (MuJoCo). The OpenCourant step follows the existing `crush` kind. |
| `policy` | policy_train, policy_robustness | Rented unless the computer has an NVIDIA GPU (Turing or newer, driver R580 or newer, which Newton and Playground's CUDA 13 path need). With no GPU and no credit, refuse training and say why. Robustness runs fall back to a short CPU run. |

`place()` in `cfd.py` already does most of this. The GPU kinds only need one more test, "is there a usable NVIDIA GPU here?", in the same way `antenna` sends runs out when the computer has no openEMS. Rented `policy` and `grasp` runs should search Vast for CUDA cards only. An A100 or H100 is fine for these, but **must never be picked for anything that needs Isaac Sim**.

## Tool by tool

| Tool | Version (9 Dec 2026) | Licence | Best at | CPU / GPU | GPU class | Headless in Docker | Platforms |
|---|---|---|---|---|---|---|---|
| **MuJoCo** | 4.1.0 (1 Dec 2026) | Apache-2.0 | Contact-rich arms, hands, humanoids; tendons; deformables; the industry's reference engine | CPU | None needed | Yes: `MUJOCO_GL=egl` (GPU) or `osmesa` (CPU) | Wheels for macOS arm64, Linux x86-64/arm64, Windows |
| **MuJoCo Warp (MJWarp)** | 4.1.0 (1 Dec 2026) | Apache-2.0 | The same physics batched over thousands of worlds; ray-traced batch cameras | NVIDIA GPU (CPU for debugging) | Any CUDA card; RT cores only for the optional OptiX renderer | Yes (pip) | Linux, Windows; macOS CPU only |
| **MJX** (MuJoCo in JAX) | 4.1.0 | Apache-2.0 | Legacy JAX path; can now call MJWarp underneath | GPU/TPU | CUDA | Yes | Linux |
| **MuJoCo Playground** | 1.1.0 (23 Nov 2026) | Apache-2.0 | Ready robots and tasks: G1, T1, Berkeley Humanoid, Go1, LEAP hand, Franka, SO-101, ALOHA; train, sysid and deploy to hardware | CPU (small) or GPU | CUDA 12 or 13 | Yes | Linux, macOS (CPU) |
| **mjlab** | 1.6.1 (15 Nov 2026) | Apache-2.0 | Isaac Lab's manager API on MJWarp: humanoid velocity tracking and motion imitation, multi-GPU | NVIDIA GPU for training | CUDA | Yes (Docker guide) | Linux; macOS for evaluation only |
| **Newton** | 1.8.0 (11 Nov 2026) | Apache-2.0 (Linux Foundation project) | Multi-solver GPU engine: MJWarp as its main rigid solver, plus VBD cloth and soft bodies, MPM granular, cables, tactile sensors, differentiable sims | GPU (macOS CPU only) | CUDA, Turing or newer, driver R580+ | Yes (pip) | Linux, Windows; macOS CPU |
| **Isaac Lab** | 3.0.0 (20 Oct 2026; main reads 3.1.0) | BSD-3 (mimic: Apache-2.0) | The largest RL task library; multi-GPU; RTX cameras and lidar | GPU | CUDA for "kit-less" Newton; **RTX** for Isaac Sim's PhysX and rendering path | Yes, headless | Linux, Windows |
| **Isaac Sim** | 6.2.0 (14 Oct 2026) | Apache-2.0 code **plus NVIDIA's proprietary Omniverse Kit and assets** (PyPI: "NVIDIA Proprietary Software") | Photoreal sensors, USD scenes, synthetic data, digital twins | GPU | **RTX only:** "GPUs without RT Cores (A100, H100) are not supported". Minimum RTX 4080 with 16 GB, 32 GB RAM, driver 595.x | Container `nvcr.io/nvidia/isaac-sim:6.2.0`, `ACCEPT_EULA=Y`, `runheadless.sh` | Ubuntu 22.04/24.04, Windows 11 (container Linux only) |
| **Genesis World** (was Genesis) | 1.5.0 (23 Nov 2026) | Apache-2.0 (the Nyx renderer ships as wheels only) | Many solvers in one scene (rigid, FEM, MPM, SPH, PBD, IPC); its compiler targets CUDA, ROCm, **Apple Metal** and CPU | CPU or GPU | CUDA, AMD, Metal | Yes | Linux, Windows, macOS |
| **Drake** | 1.59.0 (17 Nov 2026; PyPI 1.58) | BSD-3 (see the solver note under traps) | Rigorous multibody dynamics, **hydroelastic contact** (pressure patches), IK, trajectory optimisation, Graphs of Convex Sets planning | CPU | None | Yes (pip) | Ubuntu 24.04/26.04, macOS 26/27 arm64, Amazon Linux; **no Windows** (WSL) |
| **Pinocchio** | 4.1.0 (Jul 2026) | BSD-2 on GitHub (PyPI `pin` says BSD-3) | The fastest rigid-body algorithms (RNEA, ABA, CRBA, Jacobians, centroidal dynamics) and their derivatives | CPU | None | Yes | pip wheels for macOS and Linux; Windows via conda (unverified) |
| **Crocoddyl** | 3.2.1 (pip 3.2.1.1, Nov 2026) | BSD-3 | Multi-contact optimal control (DDP/FDDP) for legged and humanoid gaits | CPU | None | Yes | pip wheels for macOS and Linux |
| **PyBullet** | 3.2.7 (Jan 2025) | zlib | Older quick sims and many legacy RL tasks | CPU | None | Yes | Only a Linux x86-64 wheel on PyPI; elsewhere it builds from source. **Stale: don't build on it** |
| **Gazebo** (gz-sim) | Jetty, gz-sim 10.7 (LTS to May 2031) | Apache-2.0 | Whole-robot system tests with ROS 2: sensors, controllers, the software stack | CPU | None (optional GPU sensors) | Yes: `gz sim -s` | Ubuntu best; macOS and Windows partial |
| **ROS 2 / MoveIt 2** | ROS 2 Lyrical (release Aug 2026); MoveIt 2.15.3 | Apache-2.0 / BSD-3 | Motion planning (OMPL), collision checking and controllers for real arms | CPU | None | Yes (osrf images) | Ubuntu (Linux first) |
| **ManiSkill 3 / SAPIEN 3** | 3.0.1 / 3.0.3 (Apr / Mar 2026) | Apache-2.0 (SAPIEN's PyPI says MIT) | GPU-parallel manipulation with fast rendered cameras; benchmarks; mobile manipulators | GPU (PhysX 5) | CUDA; Vulkan for rendering | Yes | GPU sim on Linux only; CPU on Mac/Windows. Slowing: the last push was Aug 2026 |
| **robosuite** | 1.5.2 (Dec 2025) | MIT | Standard arm manipulation benchmarks and controllers on MuJoCo | CPU | None | Yes | All |
| **Brax** | 0.14.2 (Mar 2026) | Apache-2.0 | — | — | — | — | Its README: "**no longer being maintained**"; MJWarp and Playground replace it. **Skip** |

**Newer projects that matter:**
- **mjlab** and **MuJoCo Playground 1.x.** These are now the main MuJoCo training stacks. Playground moved from JAX to PyTorch on `reaf-sim` (Apache-2.0); the JAX environments sit in `rss2025`.
- **Isaac Lab 3 "kit-less".** It runs on Newton with MJWarp and no Isaac Sim at all. That makes Isaac Lab's task library usable under BSD and Apache terms, as long as no Isaac Sim assets are pulled in (see traps).
- **ProtoMotions 3.3** (NVIDIA, Apache-2.0). Humanoid motion imitation and retargeting; it trains a robot on AMASS motions "in 12 hours" (GPU unstated). The data's licence is the catch.
- **LocoMuJoCo 1.2.1** (MIT). An imitation-learning benchmark for locomotion.
- **MuJoCo MPC** (Apache-2.0). Real-time predictive control on MuJoCo. Active, but its only release is v0.1 from Feb 2024.
- **cuRobo 0.9** (NVIDIA, now Apache-2.0 on GitHub). GPU motion generation for arms: a rented runner-up for collision-free trajectories in a cluttered cell.
- **Simple** (Inria; BSD-3). The Pinocchio team's simulator. Promising, but small (249 stars, no release).
- **Also checked:**
  - Chrono 10 (BSD-3): vehicles and granular terrain.
  - Webots R2027a (Apache-2.0): an education-style complete simulator.
  - Neither beats MuJoCo for Scotty's checks.

**Speed claims need care.** Genesis advertised 43 M FPS. ManiSkill's maintainer re-ran it with substeps and an active robot and got about 0.29 M FPS on a 4090, and found Genesis 3–10× slower than ManiSkill on cube picking (his post, Jan 2025; Genesis answered with fixes). Trust a nightly benchmark on the user's own scene: MJWarp and mjlab publish theirs.

**Accuracy is about the contact model, not the engine's speed.** "Contact Models in Robotics: a Comparative Analysis" (Le Lidec et al., arXiv 2304.06372) shows MuJoCo, Drake, Bullet and others giving different answers on the same grasp and sliding cases. It is the drop-study lesson again (1.16 vs 3.0 kN on the whoop's feet): a grasp or a foot strike needs a bench check before its margin is trusted.

## Licences: what is safe and the traps

**Safe for Highland to run for paying users on rented machines** (Apache-2.0, BSD, MIT, zlib):
- MuJoCo, MuJoCo Warp, MJX, MuJoCo Playground, mjlab and reaf-sim
- Newton, Warp, Genesis World, Drake (with open solvers), Pinocchio, Coal, Crocoddyl, TSID and aligator
- TOPP-RA, Ruckig, PyBullet, Gazebo, ROS 2, MoveIt 2, ManiSkill, SAPIEN and robosuite
- Isaac Lab's own code, ProtoMotions' code and cuRobo 0.9 from GitHub
- Every robot model in MuJoCo Menagerie: I checked all 73 licence files and found no non-commercial terms. Most are BSD, MIT or Apache-style.

**Traps found:**
1. **Isaac Sim (the Omniverse Kit and NVIDIA's "additional software and materials"): don't run it on Highland's rented machines for users.** Its licence ([v. 9 June 2025](https://docs.nvidia.com/NVIDIA-IsaacSim-Additional-Software-and-Materials-License.pdf), still current on nvidia.com) says:
   - §2.2: you may not "sell, rent, sublicense, transfer, distribute or otherwise make available to others" any part of it.
   - §3: only your own employees and contractors may use it, "from your secure network".
   - §2.4: no modifying it.
   - §9.1: NVIDIA can end the licence on 30 days' notice.
   - §14.1: you indemnify NVIDIA for any product "developed or deployed with" it.
   - §12 calls medical and military uses "mission critical" and disclaims them (the Scout's paramedics).
   - §14.5 bars known military end-use.

   Running it as a paid service for outside users reads as "making it available to others". The licence says nothing explicit about hosting either way (unverified how NVIDIA reads it; ask NVIDIA in writing before trying).

   Two ways to stay clean:
   - **Local only.** A user with their own RTX card installs Isaac Sim and accepts the EULA themselves. Scotty must not set `ACCEPT_EULA=Y` on their behalf.
   - **Isaac Lab "kit-less" on Newton,** which has no Isaac Sim at all.
2. **Isaac Lab's assets.** Its README: "Assets not explicitly listed in docs/licenses … fall under the terms of the Isaac Sim License." The robot USD files fetched from NVIDIA's servers carry the same trap even in kit-less mode. Use Menagerie's MJCF models, or the user's own URDF/MJCF.
3. **Isaac Lab's bundled cuRobo licence.** Isaac Lab's `isaaclab_mimic` ships cuRobo under a proprietary NVIDIA licence (`docs/licenses/dependencies/cuRobo-license.txt`), "together with NVIDIA Isaac Lab". cuRobo's own GitHub repository is Apache-2.0 at v0.9.0. If Scotty uses cuRobo, take it from GitHub directly, not through Isaac Lab.
4. **Human motion data for humanoid imitation:**
   - **AMASS** (and the SMPL body models it uses) is licensed for "non-commercial scientific research" only. It also bans using it "to train … neural networks … for commercial use".
   - **LAFAN1** (Ubisoft) is CC BY-NC-ND 4.0.

   ProtoMotions' "AMASS in 12 hours" and LocoMuJoCo's human datasets are therefore off-limits for paying users. The code is fine; the data is not. Users must bring their own motion capture, or Highland must license the data (AMASS: ps-license@tue.mpg.de).
5. **Drake's commercial solvers:**
   - Gurobi is not in the binaries.
   - MOSEK needs the user's own licence.
   - The v1.2.0 release notes say the binaries include a pre-compiled SNOPT. I could not find the terms for using it in a paid service (unverified).

   Force the open solvers (IPOPT, Clarabel, OSQP, SCS, which Drake ships) in Scotty's Drake calls.
6. **The Franka Panda dynamics model** (Gaz et al.'s identified parameters, [repo](https://github.com/marcocognetti/FrankaEmikaPandaDynModel)) is GPL-3. Running it or using its numbers as a test is fine, but don't copy its code into Scotty.
7. **Not open, so avoid:**
   - **RaiSim** needs "a valid license and an activation key".
   - **CoppeliaSim:** the Edu edition "cannot be used commercially"; Pro and Lite are paid.
   - **MoveIt Pro** (PickNik) is proprietary, unlike MoveIt 2.

### Our own stack instead of Isaac Sim and the non-commercial data (2026-12-09)

Nothing in the plan needs Isaac Sim or AMASS. Everything below is Apache, BSD or GPL, so it can run on Highland's
rented machines for paying users.

| What Isaac Sim or AMASS gives | Ours | Licence | As good? |
|---|---|---|---|
| Physics for RL training | MuJoCo Warp, Newton (Linux Foundation, the engine Isaac Lab 3 now runs on), mjlab, MuJoCo Playground | Apache-2.0 | Yes. It is the same engine: Isaac Lab 3 "kit-less" trains on Newton/MJWarp with no Isaac Sim |
| Isaac Lab's task library | Isaac Lab 3 kit-less (BSD-3) with Menagerie's robot models, never NVIDIA's USD assets | BSD-3, Apache-2.0 | Yes, minus NVIDIA's asset packs |
| Camera images for training | MuJoCo Warp's batch renderer | Apache-2.0 | For training, yes. Not photoreal |
| Photoreal sensors and synthetic data | Blender Cycles headless (already a rented kind) with BlenderProc for labelled images | GPL-2+, GPL-3.0 | Close. Cycles is a path tracer; lidar and radar need our own ray casts (MuJoCo Warp has them) |
| Human motion for imitation (AMASS, LAFAN1) | 1. Most tasks need none: walking, balance and hand reorientation train from rewards alone (Playground, mjlab). 2. CMU's mocap database. 3. Our own capture library | CMU: "free for all uses", may go in sold products, not resold as data | Smaller than AMASS at first; it grows with every capture, and it's ours |

**Building our own motion library**
- **Capture.** Two or more phones filming a person, turned into 3D motion with an open pose model. OpenCap (Stanford,
  Apache-2.0) does the multi-camera part, but its default pose step is OpenPose, which is **non-commercial**: swap in
  an Apache model (MMPose's RTMPose, or MediaPipe Pose; check each model card's licence). An IMU suit or an optical rig
  later, if the bench needs more accuracy.
- **No SMPL.** Retarget the keypoints straight onto each robot's own model with mink (Apache-2.0, inverse kinematics
  on MuJoCo), so the non-commercial SMPL body model never enters.
- **Release terms.** Our own captures can be Apache or CC-BY, or kept as Highland's. Get each performer's written
  consent before any capture.
- **Customers' data.** Users can bring their own mocap. Scotty retargets it the same way and keeps it on their side.

Still never: Isaac Sim on rented machines (a user may run it on their own RTX card, accepting NVIDIA's terms
themselves), NVIDIA's USD assets, AMASS, SMPL, LAFAN1, OpenPose.

## What's built

**`robot_check` (Scotty 0.34, 10 Dec 2026)** covers the first build step, `arm_torques` and `arm_reach` below, as one tool. It runs on MuJoCo 4.1 (Apache-2.0), which Scotty already fetches through uv for the drop studies, rather than Pinocchio: one engine, no new download. Local CPU only, a few seconds.

- **Input:** the robot's MJCF or URDF next to the design (Menagerie's models work as they are), the end effector (a site or body), a payload in kg, each joint's motor ratings (continuous and peak N·m, max rad/s, at the joint after the gearbox; a missing peak falls back to the model's actuator forcerange × gear, or a URDF's effort limit), and a move as waypoints and times.
- **Holding torque:** the torque each joint needs against gravity at its worst pose, from 2,000 sampled poses plus the move's own, then refined joint by joint across each range (est: a worse pose may exist).
- **The move:** a clamped cubic spline through the waypoints, still at both ends; inverse dynamics (`mj_inverse`) at about 2 ms steps gives each joint's peak and RMS torque and peak speed.
- **Reach:** the furthest the end effector gets from the first joint, and the workspace box, from the same poses.
- **Collisions:** what the move drives into, the robot itself (safety) or the world (function), with depth and time.
- **Pass/fail:** PASS/FAIL lines with margins, and findings: over a peak rating (safety), over a continuous or speed rating (function), under 20 % margin (improve).
- **Checked:** a two-link arm's holding torques against m g r (within 0.5 %) and its reach against the link lengths; a turntable's peak and RMS torque and peak speed against the cubic's closed form (within 1 %); a move into a post.

**Not in it yet:** time-optimal timing (TOPP-RA, Ruckig), gearbox friction and drive current, reflected rotor inertia unless the model has armature, power and thermal models beyond RMS torque, manipulability and payload-at-reach maps, collision-free filtering of the reach, and the Franka and UR datasheet checks. A floating base (a humanoid) is held where the model puts it.

## The proposed Scotty tools

Each takes the user's robot as URDF or MJCF. Scotty's CAD export or Menagerie can supply it. Each also takes the motor and gearbox data, plus a move, a gait or a task.

### 1. `arm_torques`: joint torque and motor sizing over a trajectory (kind `robot_motion`)
- **What it does:**
  - Times the user's path at the joint speed, acceleration and jerk limits (TOPP-RA, or Ruckig for jerk limits).
  - Runs inverse dynamics (RNEA) at 1 kHz with the payload, gravity, the reflected rotor inertia and gearbox friction.
  - Reports each joint's peak and RMS torque, speed and power. It checks them against the motor's peak and continuous ratings, the gearbox's rated and momentary torque, and the drive's current.
  - Gives a thermal check from the RMS torque, and the brake's holding torque at worst pose.
- **Pick:** Pinocchio 4.1 + TOPP-RA (MIT) / Ruckig (MIT). **Runner-up:** Drake (`InverseDynamics` + its Toppra).
- **Where:** local, under a second.
- **Rented cost:** none needed.
- **Validate against:**
  - A 2-link arm in closed form.
  - The Franka Panda's identified dynamics: Gaz et al., IEEE RA-L 2019. Their measured joint torques on recorded moves should match within their published error.
  - UR5e's rated joint torques (UR datasheet; values unverified).

### 2. `arm_reach`: workspace, reach and payload at reach (kind `robot_motion`)
- **What it does:**
  - Samples the joint space (1–10 M poses).
  - Keeps only collision-free poses (Coal, the library formerly called hpp-fcl, BSD).
  - Maps the reachable volume, dexterity (manipulability, reach at given tool orientations) and the payload each pose can hold within the static torque limits.
  - Optionally checks named targets with IK.
- **Pick:** Pinocchio + Coal. **Runner-up:** Drake IK; MoveIt 2 for users already on ROS.
- **Where:** local, seconds to minutes (est).
- **Validate against:** published datasheet reach (UR5e 850 mm, Franka 855 mm) and payload curves on the same models from Menagerie.

### 3. `grasp_check`: gripper grasp stability (kind `grasp`)
- **What it does:**
  - Closes the gripper on the object at the motor's real force limit.
  - Runs a **shake test**: gravity in six directions, plus the arm's own peak accelerations from `arm_torques`.
  - Runs a **pull test**, ramping force until the object slips.
  - Sweeps friction (for example 0.3–1.0) and object mass. It reports the slip margin and the weakest direction.
- **Pick:** MuJoCo 4.1 (elliptic friction cones; the new `primalnoslip` flag). **Runner-up:** Drake hydroelastic, which gives pressure patches on soft pads.
- **Where:**
  - A handful of grasps: local, seconds each.
  - Sweeps over thousands of grasp poses × objects × friction: rented, on MuJoCo Warp on a 4090.
- **Rented cost:** 10,000 grasps in about 15 min with the boot. **About $0.20–0.40** (est).
- **Validate against:**
  - DexGraspNet's evaluation protocol (arXiv 2210.02697: the six gravity directions).
  - Le Lidec et al.'s contact cases.
  - A bench pull test with a spring scale on the printed fingers.
  - The gripper's datasheet force and payload (Robotiq 2F-85 is in Menagerie).

### 4. `hand_forces`: dexterous hand statics (kind `robot_motion`)
- **What it does:**
  - Gives the fingertip forces and the torque each finger joint, tendon or motor needs (Jacobian-transpose statics in a set of grasp poses: power grasp, pinch, tripod).
  - Gives tendon tension and pulley loads.
  - Checks thumb opposition and finger collisions.
- **Pick:** MuJoCo, which models tendons natively; Pinocchio for pure statics.
- **Where:** local, seconds.
- **Validate against:** published fingertip force and joint torque specs of the LEAP hand and Allegro (both in Menagerie). Dexterous *skill* (in-hand reorientation) goes to `policy_train`.

### 5. `humanoid_balance`: standing balance, ZMP and capture point (kind `robot_motion`)
- **What it does:**
  - Over a given motion (crouch, reach, lift), reports the CoM path, the support polygon and the ZMP margin.
  - Gives the ankle, knee and hip torques against the motors.
  - Gives the largest push the robot can stand under at each pose, from the capture point and the foot size.
  - Plans a simple walk with ZMP preview control (Kajita 2003) and reports the joint torques and the ZMP margin along it.
- **Pick:** Pinocchio (centroidal dynamics) + Highland's own preview controller (a few hundred lines; TSID, BSD, for the whole-body tracking). **Runner-up:** Drake.
- **Where:** local, seconds.
- **Validate against:** Kajita et al. 2003's preview-control walk (ICRA), and Pratt et al. 2006's capture-point push limits.

### 6. `humanoid_walk`: dynamic walking with whole-body MPC (kind `balance`)
- **What it does:**
  - Crocoddyl plans a multi-contact gait (walk, turn, step up, recover from a push) at the real torque limits.
  - MuJoCo then replays it with a whole-body controller, contact and actuator dynamics. That catches what the plan's ideal contacts miss.
  - Sweeps cover pushes, ground friction, step heights and a heavier payload.
  - Reports the peak joint torque, speed and power, foot slip and the falls.
- **Pick:** Crocoddyl 3.2 + MuJoCo. **Runner-up:** MuJoCo MPC (predictive control directly in MuJoCo); Drake.
- **Where:**
  - One gait: local, minutes (est).
  - A sweep of 200 cases: rented 64-vCPU box, about 5 min + boot, **about $0.25** (est).
- **Validate against:** the Crocoddyl paper's (arXiv 1909.04947) Talos and ANYmal gaits, with their published torques and solve times. Talos is in Menagerie as `pal_talos`.

### 7. `robot_fall`: fall and drop survival (kind `fall`)
- **What it does:**
  - Highland's two-stage drop method applied to a humanoid or arm. MuJoCo tips or drops the robot over many fall directions: tripping, power loss mid-stride, a dropped arm.
  - It reports the peak contact force on each link and the joint shock torques against each gearbox's momentary rating.
  - FEA (CalculiX) or `crush_check` (OpenCourant) turns those into safety factors on shells and printed parts.
- **Pick:** MuJoCo + FEA, which Scotty already has. **Runner-up:** MuJoCo Warp for 1,000+ fall directions on a GPU.
- **Where:** local, 10–60 min for a study, as the drones took.
- **Rented cost:** about $0.20 for a GPU sweep (est); OpenCourant cents a part.
- **Validate against:** a bench drop, as for the whoop. I found no open published humanoid fall-load data to check against (unverified). The contact law decides the answer here exactly as it did for the drones.

### 8. `policy_train`: RL policy training as a rented batch job (kind `policy`)
- **What it does:**
  - Trains a walking (velocity-tracking) policy, a hand reorientation policy or a pick policy for the user's robot, with PPO (RSL-RL), domain randomisation and the user's actuator model.
  - Returns the checkpoint (ONNX), reward curves, a video and a robustness report from tool 9.
- **Pick:** mjlab 1.6 for humanoids and legged robots, MuJoCo Playground 1.1 for arms, hands and the SO-101 path to hardware. Both run on MuJoCo Warp 4.1. **Runner-up:** Isaac Lab 3 kit-less with Newton/MJWarp (the largest task library, BSD) and **no Isaac Sim**.
- **Where:** rented NVIDIA GPU. A 4090 is the default; a 5090 or H100 for big or pixel-based jobs.
- **Published times** (MuJoCo Playground paper, arXiv 2502.08844; wall clock, flat ground, 2× RTX 4090 unless noted):

  | Task | Training time | Sim-to-real result |
  |---|---|---|
  | Go1 joystick | about 5 min | Transferred |
  | Berkeley Humanoid | under 15 min | Transferred |
  | Unitree G1 / Booster T1 | under 30 min each | Zero-shot walking and turning |
  | LEAP hand reorientation | under 30 min | Median 3.5 rotations on hardware |
  | Franka pick-cube from pixels | about 10 min on one 4090 | 12/12 real successes |

- **Rented cost (billed, 4090 at $0.73/h):**
  - G1 flat walk: about 1 h on one card. **About $0.80.**
  - Hand reorientation: **about $0.80–1.**
  - Rough terrain or perceptive walking: 2–4 h, **$1.50–3** (est).
  - Motion imitation from the user's own motion capture: 3–12 h, **$2–9** (est).
  - The tool should quote before it starts and stop at the user's cap, as `film/gpu/` does.
- **Validate against:**
  - Playground's published times and success rates (rerun its G1 and LEAP tasks first, as Scotty's flutter tool reruns the Goland wing).
  - Rudin et al. 2022, "Learning to Walk in Minutes" (arXiv 2109.11978).
  - HumanoidBench (arXiv 2403.10506) for whole-body tasks.

### 9. `policy_robustness`: sim-to-real check of a policy or controller (kind `policy`)
- **What it does:**
  - Runs the trained policy (or the user's classical controller) over thousands of randomised worlds. The ranges cover mass and CoM ±, friction, motor strength, joint friction, sensor noise and control latency, pushes and terrain.
  - Reports the failure rate, the worst cases and which parameter drives the failures.
  - Can fit the actuator model to bench logs first, with MuJoCo 4.1's `sysid` extra.
- **Pick:** MuJoCo Warp; MuJoCo's sysid. **Runner-up:** Newton.
- **Where:** a short run (dozens of episodes) on the laptop CPU; thousands rented.
- **Rented cost:** **about $0.20–0.40** a sweep (est).
- **Validate against:** Playground's real-robot results for the same robots and tasks. The real test is a hardware trial: the tool tells the user which cases to try.

### Left out on purpose
- **Photoreal sensor and synthetic-data generation** (Isaac Sim's strength). It is licence-blocked for rented use. Add it only as a local-only option for users with their own RTX card.
- **Gazebo/ROS full-stack tests.** These test the user's software, not the mechanical design. Offer them later as a container recipe for ROS users.

## Build order

1. **`arm_torques` and `arm_reach`:** built as `robot_check` on MuJoCo (above); the Franka and UR checks are still to do. Planned as pip-only (Pinocchio, Coal, TOPP-RA), laptop, the checks every arm needs, and quick to validate against Franka and UR data.
2. **`grasp_check` and `hand_forces`** on MuJoCo, which Scotty already installs for drop studies.
3. **`robot_fall`:** reuse the drop study and `crush_check` almost unchanged.
4. **`humanoid_balance`, then `humanoid_walk`** (Crocoddyl).
5. **`policy_train` and `policy_robustness`:** the first rented *GPU-compute* kind (antenna and crush are CPU). It reuses `film/gpu/`'s offer search, cost cap and watchdog, filtered to CUDA cards with driver R580 or newer. Start with Playground's G1 and LEAP tasks as the self-check.

## Not verified

- Run times marked (est). None of these tools was run. The only training times are the Playground paper's, on 2× RTX 4090.
- How NVIDIA reads Isaac Sim §2.2 for a hosted service: the licence is silent on hosting.
- Whether Vast hosts expose the Vulkan/graphics driver that Isaac Sim's container needs. Not needed if Isaac Sim stays off.
- The terms of the SNOPT build inside Drake's binaries.
- Pinocchio on native Windows (conda).
- ROS 2 Lyrical's LTS dates and its Gazebo pairing.
- gz-physics' MuJoCo plugin status: the folder exists in the repo.
- UR5e joint torque figures.
- Isaac Sim's container image size.
- Vast prices change hourly; this is one snapshot. Only 2 verified H100 SXM offers were up. Disk and traffic are extra.

## Sources

**Licences and versions (repos, licence files, PyPI; read 9 Dec 2026):**
- MuJoCo (Apache-2.0): https://github.com/google-deepmind/mujoco, changelog `doc/changelog.rst`, https://pypi.org/project/mujoco/
- MuJoCo Warp (Apache-2.0): https://github.com/google-deepmind/mujoco_warp and https://mujoco.readthedocs.io/en/latest/mjwarp/index.html
- MJX: https://pypi.org/project/mujoco-mjx/
- MuJoCo Playground (Apache-2.0): https://github.com/google-deepmind/mujoco_playground; reaf-sim: https://github.com/google-deepmind/reaf-sim
- MuJoCo Menagerie (per-model licences): https://github.com/google-deepmind/mujoco_menagerie
- mjlab (Apache-2.0): https://github.com/mujocolab/mjlab and https://arxiv.org/abs/2601.22074
- Newton (Apache-2.0): https://github.com/newton-physics/newton and https://newton-physics.github.io/newton/latest/guide/installation.html
- Warp (Apache-2.0): https://github.com/NVIDIA/warp
- Isaac Lab (BSD-3): https://github.com/isaac-sim/IsaacLab (README "License" section, `docs/licenses/dependencies/isaacsim-license.txt`, `cuRobo-license.txt`); paper https://arxiv.org/abs/2511.04831
- Isaac Lab kit-less install: https://isaac-sim.github.io/IsaacLab/v3.0.0-beta2/source/setup/installation/kitless_installation.html
- Isaac Sim: https://github.com/isaac-sim/IsaacSim (LICENSE), https://pypi.org/project/isaacsim/
- Isaac Sim additional licence: https://docs.nvidia.com/NVIDIA-IsaacSim-Additional-Software-and-Materials-License.pdf and https://www.nvidia.com/en-us/agreements/enterprise-software/isaac-sim-additional-software-and-materials-license/
- Isaac Sim requirements: https://docs.isaacsim.omniverse.nvidia.com/latest/installation/requirements.html
- Isaac Sim container: https://docs.isaacsim.omniverse.nvidia.com/latest/installation/install_container.html
- Genesis World (Apache-2.0): https://github.com/Genesis-Embodied-AI/genesis-world; Nyx: https://github.com/Genesis-Embodied-AI/genesis-nyx
- Genesis speed critique: https://stoneztao.substack.com/p/the-new-hyped-genesis-simulator-is
- Drake (BSD-3): https://github.com/RobotLocomotion/drake, https://drake.mit.edu/installation.html, https://drake.mit.edu/bazel.html, https://drake.mit.edu/release_notes/v1.2.0.html, https://drake.mit.edu/release_notes/v1.44.0.html
- Pinocchio: https://github.com/stack-of-tasks/pinocchio and https://pypi.org/project/pin/
- Crocoddyl (BSD-3): https://github.com/loco-3d/crocoddyl
- TSID: https://github.com/stack-of-tasks/tsid
- aligator: https://github.com/Simple-Robotics/aligator
- Coal (BSD): https://github.com/coal-library/coal
- TOPP-RA (MIT): https://github.com/hungpham2511/toppra
- Ruckig (MIT): https://github.com/pantor/ruckig
- PyBullet (zlib): https://github.com/bulletphysics/bullet3 and https://pypi.org/project/pybullet/
- Gazebo (Apache-2.0): https://github.com/gazebosim/gz-sim, https://github.com/gazebosim/gz-physics, https://gazebosim.org/docs/latest/releases/
- ROS 2: https://github.com/ros2/ros2
- MoveIt 2 (BSD-3): https://github.com/moveit/moveit2
- ManiSkill 3 (Apache-2.0): https://github.com/haosulab/ManiSkill and https://arxiv.org/abs/2410.00425
- SAPIEN (Apache-2.0): https://github.com/haosulab/SAPIEN
- robosuite (MIT): https://github.com/ARISE-Initiative/robosuite
- Brax (unmaintained): https://github.com/google/brax
- ProtoMotions (Apache-2.0): https://github.com/NVlabs/ProtoMotions
- LocoMuJoCo (MIT): https://github.com/robfiras/loco-mujoco
- MuJoCo MPC (Apache-2.0): https://github.com/google-deepmind/mujoco_mpc
- cuRobo (Apache-2.0 at v0.9.0): https://github.com/NVlabs/curobo
- Simple (BSD-3): https://github.com/Simple-Robotics/Simple
- Chrono (BSD-3): https://github.com/projectchrono/chrono
- Webots (Apache-2.0): https://github.com/cyberbotics/webots
- LeRobot (Apache-2.0): https://github.com/huggingface/lerobot

**Traps:**
- AMASS licence: https://amass.is.tue.mpg.de/license.html
- LAFAN1 (CC BY-NC-ND 4.0): https://github.com/ubisoft/ubisoft-laforge-animation-dataset
- RaiSim: https://github.com/raisimTech/raisimLib
- CoppeliaSim licensing: https://manual.coppeliarobotics.com/en/licensing.htm
- Franka dynamics model (GPL-3): https://github.com/marcocognetti/FrankaEmikaPandaDynModel

**Benchmarks for validation:**
- MuJoCo Playground: https://arxiv.org/abs/2502.08844
- Learning to Walk in Minutes: https://arxiv.org/abs/2109.11978
- HumanoidBench: https://arxiv.org/abs/2403.10506
- Crocoddyl: https://arxiv.org/abs/1909.04947
- Contact Models in Robotics: https://arxiv.org/abs/2304.06372
- DexGraspNet: https://arxiv.org/abs/2210.02697
- Learning Dexterous In-Hand Manipulation (OpenAI): https://arxiv.org/abs/1808.00177
- Kajita et al. 2003, "Biped walking pattern generation by using preview control of zero-moment point" (ICRA)
- Pratt et al. 2006, "Capture Point: A Step toward Humanoid Push Recovery" (Humanoids)
- Gaz et al. 2019, "Dynamic Identification of the Franka Emika Panda Robot …" (IEEE RA-L)

**Prices:** Vast.ai public offer search, `https://console.vast.ai/api/v0/bundles/`, queried 9 Dec 2026 (verified, on demand, one GPU; the CPU query returned at most 64 offers). Billing model: https://vast.ai/pricing
