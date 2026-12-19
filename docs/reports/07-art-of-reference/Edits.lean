/- Finite tables in the report can be built by enumeration. Here the index types
   are unrestricted, so the existence proofs may use Classical.choice. Lean 4.36.0. -/
namespace ReadingAnEdit
variable {I K W E : Type}

-- A value can be recovered from a key exactly when it is constant on its fibers.
open Classical in
theorem factor (d : W) (key : I → K) (v : I → W) :
    (∃ f : K → W, ∀ i, f (key i) = v i) ↔ ∀ i j, key i = key j → v i = v j :=
  ⟨fun ⟨f, ok⟩ i j h => (ok i).symm.trans ((congrArg f h).trans (ok j)),
   fun h =>
     let f := fun k => if a : ∃ i, key i = k then v (choose a) else d
     ⟨f, fun i =>
       have hit : ∃ j, key j = key i := ⟨i, rfl⟩
       (dite_eq_left hit).trans (h (choose hit) i (choose_spec hit))⟩⟩

-- Each prescribed edit sets one independent integer offset per channel.
theorem channels (key : I → K) (base : I → Int) (target : E → I → Int) :
    (∀ e, ∃ adjust : K → Int, ∀ i, adjust (key i) + base i = target e i) ↔
    ∀ i j, key i = key j → ∀ e, target e i - base i = target e j - base j :=
  ⟨fun ok i j same e =>
     let ⟨f, h⟩ := ok e
     (Int.sub_eq_iff_eq_add.mpr (h i).symm).trans
       ((congrArg f same).trans (Int.sub_eq_iff_eq_add.mpr (h j).symm).symm),
   fun same e =>
     let ⟨f, h⟩ := (factor 0 key (fun i => target e i - base i)).mpr
       (fun i j eq => same i j eq e)
     ⟨f, fun i => (Int.sub_eq_iff_eq_add.mp (h i).symm).symm⟩⟩

-- Report §4: can a reader choose one acceptable update for each visible view?
-- Different frames that give the same view must transport the update identically.
variable {R V A : Type}

theorem transport (view : R → V) (carry : R → A → A) (ok : R → A → Prop) :
    (∃ a : A, ∃ pick : V → A, ∀ r, pick (view r) = carry r a ∧ ok r (pick (view r))) ↔
    ∃ a : A, (∀ r, ok r (carry r a)) ∧ ∀ r s, view r = view s → carry r a = carry s a :=
  ⟨fun ⟨a, pick, spec⟩ =>
      ⟨a, fun r => (spec r).1 ▸ (spec r).2,
       (factor a view (fun r => carry r a)).mp ⟨pick, fun r => (spec r).1⟩⟩,
   fun ⟨a, good, same⟩ =>
      let ⟨pick, h⟩ := (factor a view (fun r => carry r a)).mpr same
      ⟨a, pick, fun r => ⟨h r, (h r).symm ▸ good r⟩⟩⟩

-- A selected and an excluded item cannot both be left interchangeable.
theorem markOneSide (sel mark : I → Prop) :
    (∀ i j, sel i → ¬ sel j → mark i ∨ mark j) ↔
    (∀ i, sel i → mark i) ∨ (∀ j, ¬ sel j → mark j) :=
  ⟨fun pairs => Classical.or_iff_not_imp_left.mpr fun missing j outside =>
      Classical.byContradiction fun unmarked =>
        missing fun i inside => (pairs i j inside outside).resolve_right unmarked,
   fun sides i j inside outside =>
      sides.elim (fun h => Or.inl (h i inside)) (fun h => Or.inr (h j outside))⟩

#print axioms factor
#print axioms channels
#print axioms transport
#print axioms markOneSide
end ReadingAnEdit
