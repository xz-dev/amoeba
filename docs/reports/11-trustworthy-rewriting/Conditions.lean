-- These are the bridge obligations, not a verification of a compiler or parser.
namespace Rewrite

variable {S T I O : Type}

def run (step : S → I → S × O) (s : S) : List I → List O
  | [] => []
  | i :: is => (step s i).2 :: run step (step s i).1 is

-- All related states must agree on both the reply and the relation on successors.
theorem histories (f : S → I → S × O) (g : T → I → T × O) (R : S → T → Prop)
    (step : ∀ s t, R s t → ∀ i, (f s i).2 = (g t i).2 ∧ R (f s i).1 (g t i).1)
    (s : S) (t : T) (h : R s t) (xs : List I) : run f s xs = run g t xs := by
  induction xs generalizing s t with
  | nil => rfl
  | cons i is ih =>
    rw [run, run, (step s t h i).1, ih _ _ (step s t h i).2]

#print axioms histories

-- One decision must work for every world compatible with the same observation.
-- This form asks for a default even on unused observations.
theorem decision {W A : Type} (see : W → O → Prop) (ok : W → A → Prop) :
    (∃ d : O → A, ∀ o w, see w o → ok w (d o)) ↔
    (∀ o, ∃ a, ∀ w, see w o → ok w a) :=
  ⟨fun ⟨d, h⟩ o => ⟨d o, h o⟩, fun h => ⟨fun o => (h o).choose, fun o => (h o).choose_spec⟩⟩

#print axioms decision

-- An edit can set the next slot to A or B but cannot leave it free.
def Fits (slot : Option Bool) : List Bool → Prop
  | [] => True
  | k :: ks => (slot = none ∨ slot = some k) ∧ ∃ b, Fits (some b) ks

theorem nextSlot : ∀ ks, ∃ b, Fits (some b) ks
  | [] => ⟨true, trivial⟩
  | k :: ks => ⟨k, Or.inr rfl, nextSlot ks⟩

theorem offline : ∀ ks, Fits none ks
  | [] => trivial
  | _ :: ks => ⟨Or.inl rfl, nextSlot ks⟩

-- After the first edit the adversary can always ask for the opposite slot.
theorem online : ¬ ∃ b, ∀ k, Fits (some b) [k] :=
  fun ⟨b, h⟩ => match b, (h (!b)).1 with
    | true, .inl e | true, .inr e | false, .inl e | false, .inr e => nomatch e

#print axioms offline
#print axioms online
end Rewrite
