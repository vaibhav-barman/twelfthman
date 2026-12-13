# TWELFTHMAN T20 Fantasy Cricket Scoring System
> *Demo Only — Synthetic T20 fantasy scoring rules for prototype demonstration.*

## Batting Points and Milestones
All batters, wicketkeepers, all-rounders, and bowlers earn the following batting points in T20 matches:
- **Run Scored**: **+1 point** per run.
- **Boundary Bonus (Four)**: **+1 bonus point** (in addition to the 4 run points).
- **Six Bonus**: **+2 bonus points** (in addition to the 6 run points).
- **30-Run Milestone Bonus**: **+4 points**.
- **Half-Century (50 Runs) Bonus**: **+8 points** (replaces the 30-run bonus; milestones do not stack).
- **Century (100 Runs) Bonus**: **+16 points** (replaces the 50-run bonus).
- **Dismissal for a Duck (0 runs)**: **-2 points** (applies to `BAT`, `WK`, and `AR` only; pure `BOWL` players are exempt from duck penalties).

## Bowling Points and Maiden Over Bonus
Bowlers and all-rounders earn the following bowling points in T20 matches:
- **Wicket Taken** (excluding run-outs): **+25 points** per wicket.
- **LBW or Bowled Dismissal Bonus**: **+8 extra points** per wicket dismissed LBW or Bowled.
- **3-Wicket Haul Bonus**: **+4 points**.
- **4-Wicket Haul Bonus**: **+8 points** (replaces 3-wicket bonus).
- **5-Wicket Haul Bonus**: **+16 points** (replaces 4-wicket bonus).
- **Maiden Over**: **+12 points** for every completed maiden over (an over in which 0 runs are conceded off the bat, wides, or no-balls).

## Fielding Points
Every player in the Playing XI earns fielding points:
- **Catch**: **+8 points** per catch.
- **3-Catch Bonus**: **+4 bonus points** for taking 3 or more catches in an innings.
- **Stumping**: **+12 points** per stumping.
- **Run-Out (Direct Hit)**: **+12 points** to the fielder executing a direct hit.
- **Run-Out (Indirect / Assisted)**: **+6 points** to the thrower and **+6 points** to the catcher/remover of the bails.

## Economy Rate and Strike Rate Bonuses
- **Economy Rate Points** (applicable only if a player bowls a **minimum of 2 overs**):
  - Below 5.00 runs per over: **+6 points**
  - Between 5.00 and 5.99 runs per over: **+4 points**
  - Between 6.00 and 7.00 runs per over: **+2 points**
  - Between 10.00 and 11.00 runs per over: **-2 points**
  - Between 11.01 and 12.00 runs per over: **-4 points**
  - Above 12.00 runs per over: **-6 points**
- **Strike Rate Points** (applicable to `BAT`, `WK`, and `AR` facing a **minimum of 10 balls**; exempt for `BOWL`):
  - Above 170.00 strike rate: **+6 points**
  - Between 150.01 and 170.00: **+4 points**
  - Between 130.00 and 150.00: **+2 points**
  - Between 60.00 and 70.00: **-2 points**
  - Between 50.00 and 59.99: **-4 points**
  - Below 50.00 strike rate: **-6 points**

## Captain, Vice-Captain, and Playing XI Multipliers
- **Announced in Starting Playing XI**: **+4 points** awarded automatically to every player confirmed in the starting XI at the toss.
- **Captain (C) Multiplier**: **2x (2.0x)** total fantasy points earned by the selected Captain across batting, bowling, fielding, and bonuses (negative points are also multiplied by 2x).
- **Vice-Captain (VC) Multiplier**: **1.5x** total fantasy points earned by the selected Vice-Captain (negative points are also multiplied by 1.5x).
- **Impact / Concussion Substitute**: A substitute who enters play receives **+4 appearance points** plus standard match action points.
