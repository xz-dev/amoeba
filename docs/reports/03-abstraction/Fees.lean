/- Two pure folds, with mathematical natural numbers. No payment events. -/
namespace Fees
variable (p t : Nat)

def direct (xs : List Nat) (a : Nat) : Nat :=
  xs.foldl (fun f x => if x < t then f+p else f) a

def refund (xs : List Nat) (b : Nat) : Nat :=
  xs.foldl (fun f x => if t ≤ x then f-p else f) b

def bill (xs : List Nat) : Nat := p * (xs.filter (fun x => x < t)).length

theorem compress (xs : List Nat) (a : Nat) :
    direct p t xs a = a + bill p t xs ∧ refund p t xs (a + p * xs.length) = a + bill p t xs := by
  induction xs generalizing a with
  | nil => exact ⟨rfl, rfl⟩
  | cons x xs ih =>
    by_cases small : x < t
    · simpa [direct,refund,bill,small,Nat.not_le_of_lt small,Nat.mul_add,Nat.add_assoc,Nat.add_comm,Nat.add_left_comm] using ih (a+p)
    · simpa [direct,refund,bill,small,Nat.le_of_not_lt small,Nat.mul_succ,← Nat.add_assoc] using ih a

#print axioms compress
#eval (direct 8 100 [100] 0, refund 8 100 [100] 8, refund 8 101 [100] 8)
end Fees
