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
