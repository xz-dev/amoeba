/- Lean 4.36.0, no imports beyond Init. Run with:
   lean +leanprover/lean4:v4.36.0 Decisions.lean
   Observations are relations, not necessarily deterministic functions. -/
namespace Decisions
variable {M O A : Type}

def Solves (seen : M → O → Prop) (ok : M → A → Prop) : Prop :=
  ∀ o, (∃ m, seen m o) → ∃ a, ∀ m, seen m o → ok m a

-- Every nonempty group that can give one common observation must admit one common answer.
theorem groupCriterion (seen : M → O → Prop) (ok : M → A → Prop) :
    Solves seen ok ↔ ∀ S : M → Prop, (∃ m, S m) →
      (∃ o, ∀ m, S m → seen m o) → ∃ a, ∀ m, S m → ok m a :=
  ⟨fun h _ ⟨m, hm⟩ ⟨o, common⟩ =>
    (h o ⟨m, common m hm⟩).elim fun a ha => ⟨a, fun n hn => ha n (common n hn)⟩,
   fun h o ho => h (fun m => seen m o) ho ⟨o, fun _ hm => hm⟩⟩

-- Single-valued questions give exactly the pair test. For deterministic observations
-- use seen m o := view m = o; then the right hand side says ker view ⊆ ker q.
theorem uniqueAnswer (seen : M → O → Prop) (q : M → A) :
    Solves seen (fun m a => q m = a) ↔
    ∀ m n o, seen m o → seen n o → q m = q n :=
  ⟨fun h m n o hm hn =>
    (h o ⟨m, hm⟩).elim fun _ valid => (valid m hm).trans (valid n hn).symm,
   fun h o ⟨m, hm⟩ => ⟨q m, fun n hn => h n m o hn hm⟩⟩

-- None means inconsistent evidence. Some [] means no shared action.
def choices (state : List M) (actions : List A) (ok : M → A → Bool) : Option (List A) :=
  match state with
  | [] => none
  | m :: ms => some (actions.filter fun a => (m :: ms).all fun n => ok n a)

theorem inconsistent (actions : List A) (ok : M → A → Bool) :
    choices [] actions ok = none := rfl

theorem memChoices (m : M) (ms : List M) (actions : List A) (ok : M → A → Bool) (a : A) :
    a ∈ (choices (m :: ms) actions ok).getD [] ↔
      a ∈ actions ∧ ∀ n ∈ m :: ms, ok n a = true :=
  List.mem_filter.trans (and_congr_right fun _ => List.all_eq_true)

-- For every pair there is a shared answer; for the whole triple there is none.
abbrev different (m a : Fin 3) : Prop := m ≠ a

theorem pairsDoNotSuffice :
    (∀ m n : Fin 3, ∃ a, different m a ∧ different n a) ∧
    ¬ (∃ a, ∀ m, different m a) := by decide

-- A response stream with t initial timeouts before S or D. Each client call
-- has a fresh width w; b counts business calls still available, not retries.
def sends (w : Nat) : Nat → Nat → Nat
  | 0, _ => 0
  | b + 1, t => if t < w then t + 1 else w + sends w b (t - w)

theorem countLaw (w b t : Nat) : sends w b t = min (t + 1) (b * w) := by
  induction b generalizing t with
  | zero => simp [sends]
  | succ b ih =>
    rw [sends, ih, Nat.succ_mul]
    split <;> omega

-- r and c now denote retries (excluding the first attempt). The upper bound
-- is attained when all attempts time out. An all-timeout prefix suffices.
def capacity (r c : Nat) := (r + 1) * (c + 1)

theorem boundAttained (r c : Nat) :
    sends (c + 1) (r + 1) (capacity r c) = capacity r c :=
  (countLaw _ _ _).trans (Nat.min_eq_right (Nat.le_succ _))

theorem budget (r C B : Nat) :
    (∀ c, c ≤ C → capacity r c ≤ B) ↔ r + 1 ≤ B / (C + 1) :=
  ⟨fun h => (Nat.le_div_iff_mul_le (Nat.succ_pos C)).mpr (h C (Nat.le_refl C)),
   fun h _ hc => Nat.le_trans (Nat.mul_le_mul_left (r + 1) (Nat.succ_le_succ hc))
      ((Nat.le_div_iff_mul_le (Nat.succ_pos C)).mp h)⟩

theorem onlyZero (r : Nat) : (∀ c, c ≤ 3 → capacity r c ≤ 4) ↔ r = 0 :=
  (budget r 3 4).trans
    ⟨fun h => Nat.eq_zero_of_le_zero (Nat.le_of_succ_le_succ (show r + 1 ≤ 1 from h)),
     fun h => h.symm ▸ (show 0 + 1 ≤ 4 / (3 + 1) from Nat.le_refl 1)⟩

theorem unbounded (r : Nat) : ¬ (∀ c, capacity r c ≤ 4) :=
  fun h => Nat.not_succ_le_self 4 (Nat.le_trans
    (Nat.mul_le_mul_right 5 (Nat.succ_le_succ (Nat.zero_le r))) (h 4))

-- The second requirement is for T,S at the *send* boundary, not the client API.
-- With timeout-only retries, reaching the second send returns S on this stream.
abbrev good (c r : Nat) := capacity r c ≤ 4 ∧ sends (c + 1) (r + 1) 1 = 2

theorem noFixedBudget : ¬ ∃ r, ∀ c, c ≤ 3 → good c r :=
  fun ⟨r, h⟩ =>
    let eq := (onlyZero r).mp (fun c hc => (h c hc).1)
    let one : sends 1 (r + 1) 1 = 1 := eq.symm ▸ (show sends 1 (0 + 1) 1 = 1 from rfl)
    (show (1 : Nat) ≠ 2 from by decide) (one.symm.trans (h 0 (Nat.zero_le 3)).2)

-- Probe at the original r=3. If the first client call consumes just T,
-- it takes a second client call to get S. Otherwise the first call succeeds.
def observedCalls (c : Nat) : Nat := if sends (c + 1) 1 1 = 1 then 2 else 1

theorem probeWorks : ∀ c : Fin 4, good c.val (observedCalls c.val - 1) := by decide

theorem actionable : Solves (fun (c : Fin 4) o => observedCalls c.val = o)
    (fun c r => good c.val r) :=
  fun o _ => ⟨o - 1, fun c h => h ▸ probeWorks c⟩

theorem stillAmbiguous : observedCalls 1 = observedCalls 3 ∧ (1 : Nat) ≠ 3 := by decide

theorem aloneNotEnough : ¬ Solves (fun (_ : Fin 4) (_ : Unit) => True)
    (fun c r => good c.val r) :=
  fun h => (h () ⟨0, True.intro⟩).elim fun r hr =>
    noFixedBudget ⟨r, fun c hc => hr ⟨c, Nat.lt_succ_of_le hc⟩ True.intro⟩

#print axioms noFixedBudget
#print axioms probeWorks
#print axioms actionable
#print axioms stillAmbiguous
#print axioms aloneNotEnough
#print axioms countLaw
#print axioms boundAttained
#print axioms budget
#print axioms onlyZero
#print axioms unbounded
#print axioms inconsistent
#print axioms groupCriterion
#print axioms uniqueAnswer
#print axioms memChoices
#print axioms pairsDoNotSuffice
end Decisions
