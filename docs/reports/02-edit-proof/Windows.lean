/- Research note: a deterministic, clock-free summary for B = 2*h, h positive.
   The contract is derived from the retry count formula; no I/O is modeled here.
   Run: lean +leanprover/lean4:v4.36.0 Windows.lean -/
namespace Windows

abbrev Good (h c r : Nat) := 2 ≤ (r+1)*(c+1) ∧ (r+1)*(c+1) ≤ 2*h

theorem mustZero {h c r : Nat} (high : h ≤ c) (ok : Good h c r) : r = 0 :=
  if eq : r = 0 then eq else
    let two : 2 ≤ r + 1 := Nat.succ_le_succ (Nat.zero_lt_of_ne_zero eq)
    let bad : c + 1 ≤ h := Nat.le_of_mul_le_mul_left
      (Nat.le_trans (Nat.mul_le_mul_right (c+1) two) ok.2) (by decide)
    False.elim (Nat.not_succ_le_self c (Nat.le_trans bad high))

theorem mustRetry {h r : Nat} (ok : Good h 0 r) : r ≠ 0 :=
  fun eq => (show ¬ (2 ≤ (0+1)*(0+1) : Prop) from by decide)
    (Eq.mp (congrArg (fun k => 2 ≤ (k+1)*(0+1)) eq) ok.1)

section
variable {Z : Type} (s : Nat → Z) (step : Z → Z) (out : Z → Nat)
variable (next : ∀ n, s (n+1) = step (s n))
include next

theorem shift {i j : Nat} (eq : s i = s j) : ∀ k, s (i+k) = s (j+k) :=
  Nat.rec (motive := fun k => s (i+k) = s (j+k)) eq
    (fun k ih => (next (i+k)).trans ((congrArg step ih).trans (next (j+k)).symm))

-- Repeating a state before emitting anything but zero traps us in zeros forever.
theorem loopZero {i j : Nat} (lt : i < j) (eq : s i = s j)
    (early : ∀ n, n < j → out (s n) = 0) : ∀ n, out (s n) = 0 :=
  fun n => Nat.strongRecOn (motive := fun k => out (s k) = 0) n fun m ih =>
    if l : m < j then early m l else
      let same := (shift s step next eq (m-j)).trans (congrArg s (Nat.add_sub_of_le (Nat.le_of_not_gt l)))
      (congrArg out same).symm.trans (ih (i+(m-j)) (by omega))

-- Follow the history starting at c = 2*h-1 consisting only of decrements.
-- Every correct deterministic machine must visit h+1 distinct states.
theorem lower {h : Nat}
    (correct : ∀ n, Good h (2*h-1-n) (out (s n)))
    {i j : Nat} (lt : i < j) (bound : j ≤ h) : s i ≠ s j :=
  fun eq =>
    let early : ∀ n, n < j → out (s n) = 0 := fun n hn =>
      mustZero (show h ≤ 2*h-1-n from by omega) (correct n)
    let last : Good h 0 (out (s (2*h-1))) := Nat.sub_self (2*h-1) ▸ correct (2*h-1)
    mustRetry last (loopZero s step out next lt eq early (2*h-1))
end

/- Matching upper bound: memory i means that c is in [i, i+h).
   These windows overlap. A probe retains just whether c < h. -/
abbrev Holds (h i c : Nat) := i ≤ h ∧ i ≤ c ∧ c < i + h

theorem lowStart {h c : Nat} (l : c < h) : Holds h 0 c := by omega

theorem highStart {h c : Nat} (l : h ≤ c) (u : c < 2*h) : Holds h h c := by omega

theorem dec {h i c : Nat} (a : Holds h i c) : Holds h (i-1) (c-1) := by omega

theorem inc {h i c : Nat} (a : Holds h i c) :
    Holds h (min (i+1) h) (min (c+1) (2*h-1)) := by omega

def advise : Nat → Nat
  | 0 => 1
  | _ + 1 => 0

theorem upper {h i c : Nat} (a : Holds h i c) : Good h c (advise i) :=
  match i with
  | 0 => show 2 ≤ 2*(c+1) ∧ 2*(c+1) ≤ 2*h from by omega
  | _ + 1 => show 2 ≤ 1*(c+1) ∧ 1*(c+1) ≤ 2*h from by omega

#print axioms mustZero
#print axioms mustRetry
#print axioms shift
#print axioms loopZero
#print axioms lower
#print axioms lowStart
#print axioms highStart
#print axioms dec
#print axioms inc
#print axioms upper
end Windows
