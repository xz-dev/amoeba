/- Three checks for the report, using only Lean 4.36.0's Init.
   These are statements about mathematical values, not the Amoeba parser. -/
namespace ReadingTypes

variable {A B E : Type} (f : A → B) (x : A)
#check (f : A → B)
#check (f x : B)

def increment (n : Nat) : Nat := n + 1
def square (n : Nat) : Nat := n * n
#check (increment : Nat → Nat)
#check (square : Nat → Nat)
theorem differentAnswers : increment 3 ≠ square 3 := by decide

abbrev OrderNumber := Nat
abbrev UserNumber := Nat
example (n : OrderNumber) : UserNumber := n

structure OrderId where value : Nat
structure UserId where value : Nat
example (n : OrderId) : UserId := by
  fail_if_success exact n
  exact ⟨n.value⟩

abbrev Month := { n : Nat // 1 ≤ n ∧ n ≤ 12 }
example : Month := ⟨6, by decide⟩
theorem noThirteenth (m : Month) : m.val ≠ 13 :=
  Nat.ne_of_lt (Nat.lt_succ_of_le m.property.2)

-- Retain every success but collapse all failures to one answer.
def forgetReason : Sum A E → Option A
  | .inl x => some x
  | .inr _ => none

theorem canForget (e₀ : E) (handle : Sum A E → B) :
    (∃ k : Option A → B, ∀ r, k (forgetReason r) = handle r) ↔
    ∀ e e', handle (.inr e) = handle (.inr e') :=
  ⟨fun ⟨_, ok⟩ e e' => (ok (.inr e)).symm.trans (ok (.inr e')),
   fun h => ⟨(fun | some x => handle (.inl x) | none => handle (.inr e₀)),
             (fun | .inl _ => rfl | .inr e => h e₀ e)⟩⟩

#print axioms differentAnswers
#print axioms noThirteenth
#print axioms canForget
end ReadingTypes
