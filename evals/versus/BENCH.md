# Two robots on paper against the best real ones

Written and committed before any test here was run. Same code, same limits, same tuning for every robot. It does not read
what a design claims about itself, and does not use Scotty's motor model (the weekly grader does, and Scotty's robot was
designed with it).

**100 means as good as the best real robot that has published the number.** (P) is a maker's published number, (T) a
target of ours where nobody publishes one. A check is a share from 0 to 1 of that; a missing thing is 0. Nine subjects,
the same weight each; a subject is the mean of its checks; the total is the mean of the subjects.

The real robots are not scored: their files aren't public. Tesla has published no data sheet for Optimus, so only the
hand it showed (22 movements, November 2024) is used.

Known beforehand, and so not blind: both robots' parts lists and reports had been read, and the weekly grader had been run.

## 1. Hands
- Movements in each hand that a drawn mechanism makes, of 22 (P Optimus). A joint with no drawn drive doesn't count.
- Thumb opposition: Kapandji's 0 to 10, the thumb tip within 15 mm of each place, the first miss ends it. Finger joints
  move as the design says, 1:1 after the knuckle, whether or not the linkage is drawn (the line above judges that).
- Finger curl: knuckle + middle + end joint before parts run into each other, of 260 degrees (T, a human finger).
- Hook grip held continuously by four fingers of one hand, load one phalanx out, of 20 kg (P Atlas, one-handed).
- Human size: length and breadth against 189 x 86 mm, 1 within 10 %, 0 at 50 % over or under.
- Touch sensors (P Figure 03 3 g; Atlas fingers and palm). Soft grip surface on the fingers (P Figure 03).

## 2. Strength, from the motors as drawn
- Sustained load in both hands, elbows at 90 degrees, of 30 kg (P Atlas). Instant, of 50 kg (P Atlas). The grip limits both.
- Peak knee torque of 360 N m, peak arm torque of 120 N m (P Unitree H2).
- Peak torque per kg of the knee actuator, of 189 N m/kg (P Unitree H1).

Motor method: motor constant from air-gap flux, gap radius, stack and copper volume read off the drawn solids. Continuous is
the torque at which the winding reaches 130 C in a closed housing in still 35 C air, at half speed. Peak is the least of
60 kPa of air-gap shear and a tooth root at yield. Gearbox 94 % for two stages, 90 % for three.

## 3. Walking and balance
- Fastest walk on flat ground over 10 steps, of 1.2 m/s (P Figure 03). One walking controller, one grid of settings, for both.
- Biggest shove survived without a step from front, back, left and right: each of a 0.4 m/s change in speed (T).
- Squat to 90 degrees of knee and back with 5 kg in each hand (T).

## 4. Body and movement
- Driven movements, of 56 (P Atlas). Reach overhead, of 2.3 m (P Atlas).
- Each body joint's ordered range before parts run into each other.
- 400 random poses over 70 % of every body joint's range, the share with no clash (T 100 %).
- Covers over motors and wires (P Figure 03 soft covers). Rubber or soft soles (T).

## 5. Motors and gears
- Tooth bending: safety factor 1.5 on yield at the joint's ordered peak. Tooth surface (Hertz) pressure at that peak under
  1.6 x 1090 MPa for H900 steel (T).
- Parts inside an actuator that overlap: share of sizes with none over 2 mm3.
- Output shaft held at two places. Angle sensor on the output, so it knows its pose at power-on.
- Driver board drawn for each size of actuator that fits it, and its 60 A peak enough for the joint's peak.

## 6. Wiring in motion
- Leads that cross a joint and are long enough over its whole range, of all that cross one.
- Leads never more than 150 mm between fastenings.
- Leads that pass within 5 mm of the moving joint's line or run in a cover, so that the joint doesn't drag them (T).

## 7. Senses and safety (each there or not, in the parts list)
Camera; depth; view all round (P Atlas); motion sensor; foot force; touch; output angle; microphone and speaker (P Figure 03);
emergency stop; charging inlet or swappable pack (P both); fuses; seal or water rating (P Atlas IP67).

## 8. Endurance
- Hours standing with 5 kg in each hand, and hours walking at 0.4 m/s, each of 4 h (P Atlas), from one power model.

## 9. Buildable
- Screwed joints between made parts where at least two screw holes line up, of all.
- Parts that overlap when standing. Made parts with no wall under 0.8 mm. Parts held by something, back to the pelvis.

## Sources
Atlas spec sheet rev 10/15/2026 and product page (bostondynamics.com); figure.ai/figure and Introducing Figure 03; unitree.com
H1 and H2; Wikipedia, Optimus (robot) and Kapandji score; hand size: PMC tables, adult male medians 188 x 86 mm.

## Not tested
Strength of the brackets between joints, fatigue, screws, gear wear, noise, software, cost. Nothing here has been built.

## Changed after the first trial run (Fable's robot only had been scored; Scotty's had stopped on a file-reading error)
Mistakes in the tests, each changed the same way for both:
- Copper comes from the room between the drawn stator teeth, 40 % filled. One robot draws its winding as solid copper, the other as
  wire and air, so the winding's own volume meant two things.
- Kapandji counts the places reached, rather than stopping at the first one missed, with the thumb stepped twice as finely.
- Breadth is across the four finger roots, as it is measured on a person, not over the thumb's mount.
- The balance feedback in the squat no longer fights the lean forward the squat itself plans.
- The cooling rule is checked against eight real motors' data sheets (printed at the top of each run).
- The squat brings the arms forward: with them hanging and ankles that bend 28 degrees, no body can keep its weight over its feet.
- Crash fixed, no rule changed: the collision library's callback failed silently, so body movement first scored 1.00 for both.

## Final, 16 December 2026: Scotty v001 63.9, Fable 5.2 alone 65.8. Scoring frozen by the owner after the first full run
| | hands | strength | walking | body | motors | wiring | senses | endurance | buildable |
|---|---|---|---|---|---|---|---|---|---|
| Scotty | 46.4 | 80.3 | 85.2 | 56.4 | 45.0 | 63.7 | 33.3 | 66.3 | 98.4 |
| Fable | 55.8 | 87.4 | 66.5 | 55.3 | 75.8 | 65.3 | 8.3 | 92.2 | 85.9 |

Read it as a tie. Marks known to be wrong and left as they are, with what each is worth on the total:
- Scotty +1.7: flux ring and magnets "overlap" by 24 to 126 mm3, about the facets of two drawn cylinders.
- Scotty +3.4: the test's own servo makes the light neck shake, and charges 503 W for standing.
- Fable +0.7: its 64 "loose" parts are all sets of screws, which its file doesn't link to what they hold.
- With those three put right it is Scotty 69.0, Fable 66.5: the lead changes hands, so neither has one.
- The round board is read as 30 mm, its radius, for Scotty (it is 60): worth under 0.2 to it.
- Fable's fall in the deep squat (worth 1.5) is one path and one controller; it has not been looked into.
- The cooling rule is within 30 % of six real motors and about double two high-geared ones.
