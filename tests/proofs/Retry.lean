import Generated

/- Counts completed calls, including the first, for total responses indexed from zero.
   Neither finite exhaustion (R5), negative budgets (R6), nor service termination is modeled. -/
open Amoeba

theorem zeroBudget (responses : Nat → Response) : run 0 responses = (responses 0, 1) := by
  rfl

private theorem loopBounds (responses : Nat → Response) (r count : Nat) (current : Response) :
    count ≤ (loop responses current count r).2 ∧
    (loop responses current count r).2 ≤ count + r := by
  induction r generalizing count current with
  | zero => exact ⟨Nat.le_refl _, Nat.le_refl _⟩
  | succ r ih =>
    rw [loop]
    split
    · obtain ⟨lower, upper⟩ := ih (count + 1) (responses count)
      rw [Nat.succ_add] at upper
      exact ⟨Nat.le_trans (Nat.le_succ count) lower, upper⟩
    · exact ⟨Nat.le_refl _, Nat.le_add_right _ _⟩

theorem countBounds (r : Nat) (responses : Nat → Response) :
    1 ≤ (run r responses).2 ∧ (run r responses).2 ≤ r + 1 := by
  rw [Nat.add_comm r 1]
  exact loopBounds responses r 1 (responses 0)

theorem refusalR2 : entry (fun i => if i = 0 then .D else .S) = (.D, 1) := by
  rfl

theorem successR3 : entry (fun i => if i < 3 then .T else .S) = (.S, 4) := by
  rfl
