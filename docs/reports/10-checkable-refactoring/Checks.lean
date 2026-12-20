-- Mathematical slices; these are not the semantics of the source languages.
namespace Slice

def debit (r a : Nat) := if r ≥ a then r - a else r
def consume (n u a : Nat) := if n ≥ u + a then u + a else u

theorem step (n u r a : Nat) (h : r + u = n) :
    debit r a + consume n u a = n ∧ debit r a = n - consume n u a := by
  grind [debit, consume]

def balances (r : Nat) : List Nat → List Nat
  | [] => []
  | a :: xs => debit r a :: balances (debit r a) xs

def usage (n u : Nat) : List Nat → List Nat
  | [] => []
  | a :: xs => (n - consume n u a) :: usage n (consume n u a) xs

theorem sameReplies (n u r : Nat) (xs : List Nat) (h : r + u = n) :
    balances r xs = usage n u xs := by
  induction xs generalizing r u with
  | nil => rfl
  | cons a xs ih => rw [balances, usage, ih _ _ (step n u r a h).1, (step n u r a h).2]

theorem fragmented (n u a : Nat) :
    (min (if n > u then n - u else 0) a) =
    (if u ≥ n then 0 else if n ≥ u + a then a else n - u) := by grind

theorem shadow (x : Nat) :
    (if x ≥ 100 then 1 else if x ≥ 200 then 2 else 0) = (if x ≥ 100 then 1 else 0) := by grind

theorem headroom (f t i j : Nat) :
    (f - t) + (i - j) = (f + i) - (t + j) ↔
    ¬ ((f < t ∧ j < i) ∨ (t < f ∧ i < j)) := by omega

theorem sizes (d c v : Nat) (pos : 0 < min d c) :
    let q := min d c
    let f := min q 32
    let o := if v > 3 ∧ c > 1 then min (min q (v - 2)) 8 else 1
    (q = f ∧ f = o) ↔ q = 1 ∨ (q ≤ 8 ∧ q + 2 ≤ v) := by grind

-- The penultimate PR revision only clamps the inactive term before addition.
theorem previous (f t i j : Nat) :
    (f - t) + (i - j) = (f + (i - j)) - t ↔ ¬ (f < t ∧ j < i) := by omega

-- RX metadata only, before reusing the field for TX. Assume no u16 overflow.
def rxCode : Option Nat → Nat
  | none => 0
  | some i => i + 1

def rxRead (code : Nat) := if code = 0 then none else some (code - 1)

theorem rxInverse (i : Option Nat) : rxRead (rxCode i) = i := by
  cases i <;> simp [rxRead, rxCode]

theorem codeInverse (code : Nat) : rxCode (rxRead code) = code := by
  cases code <;> simp [rxRead, rxCode]

theorem quotientLoss (m : Nat) (hm : m > 0) :
    (0 % m = m % m) ∧ (0 : Nat) ≠ m := by simp [Nat.ne_of_lt hm]

#print axioms previous
#print axioms rxInverse
#print axioms codeInverse
#print axioms quotientLoss
#print axioms sameReplies
#print axioms fragmented
#print axioms shadow
#print axioms headroom
#print axioms sizes

end Slice
