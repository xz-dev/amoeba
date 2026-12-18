/- Proofs for the two reductions in §4.6. Only the mathematical models, not a parser
   or any particular implementation of the work-list algorithm. Lean 4.36.0, Init. -/
namespace Local
variable {X S Z : Type}

def inc (F : List X → Int) (u : List X) (x : X) := F (u ++ [x]) - F u

theorem compareAll (F G : List X → Int) :
    (∀ xs, F xs = G xs) ↔ F [] = G [] ∧ ∀ u x, inc F u x = inc G u x :=
  ⟨fun same => ⟨same [], fun u x => by simp only [inc, same]⟩,
   fun h xs =>
    have rev : ∀ ys : List X, F ys.reverse = G ys.reverse :=
      List.rec (motive := fun ys => F ys.reverse = G ys.reverse) h.1 fun x ys ih =>
        have step : F (ys.reverse ++ [x]) - F ys.reverse =
            G (ys.reverse ++ [x]) - G ys.reverse := h.2 _ _
        have equal : F (ys.reverse ++ [x]) = G (ys.reverse ++ [x]) := by omega
        (List.reverse_cons (a := x) (as := ys)).symm ▸ equal
    (List.reverse_reverse xs) ▸ rev xs.reverse⟩

def addUp (base : Int) (f : X → Int) (xs : List X) := base + (xs.map f).sum

theorem one (base : Int) (f : X → Int) (u : List X) (x : X) :
    inc (addUp base f) u x = f x := by simp +arith [inc, addUp]

theorem extract (F : List X → Int) :
    (∀ xs, F xs = addUp (F []) (inc F []) xs) ↔ ∀ u x, inc F u x = inc F [] x :=
  (compareAll F (addUp (F []) (inc F []))).trans
    ⟨fun ok u x => (ok.2 u x).trans (one _ _ _ _),
     fun h => ⟨by simp [addUp], fun u x => (h u x).trans (one _ _ _ _).symm⟩⟩

section
variable (next : S → X → S) (cost : S → X → Int) (e : S → Int) (start : S × Int)

def run (xs : List X) := xs.foldl (fun p x => (next p.1 x, p.2 + cost p.1 x)) start

def result (xs : List X) : Int :=
  let p := run next cost start xs
  p.2 + e p.1

theorem edge (u : List X) (x : X) :
    let q := (run next cost start u).1
    inc (result next cost e start) u x = cost q x + e (next q x) - e q := by
  simp +arith [inc, result, run, List.foldl_append]
end

-- One pure Boolean result per key, shared by all contexts with that key.
def allows (key : X → Z) (ok : X → Bool → Prop) (z : Z) (b : Bool) :=
  ∀ x, key x = z → ok x b

theorem atPort (key : X → Z) (ok : X → Bool → Prop) (h : Z → Bool) :
    (∀ x, ok x (h (key x))) ↔ ∀ z, allows key ok z (h z) :=
  ⟨fun all _ x eq => eq ▸ all x, fun localOK x => localOK (key x) x rfl⟩

theorem changedKeys (old new : Z → Bool → Prop) (h : Z → Bool)
    (was : ∀ z, old z (h z)) :
    (∀ z, new z (h z)) ↔ ∀ z, (∃ b, old z b ∧ ¬ new z b) → new z (h z) :=
  ⟨fun all z _ => all z, fun check z => Classical.byContradiction fun bad =>
    bad (check z ⟨h z, was z, bad⟩)⟩

def free (x : Nat × Bool) := x.2 || decide (100 ≤ x.1)

theorem insufficientKey : ¬ ∃ h : Nat → Bool, ∀ x : Nat × Bool, h x.1 = free x :=
  fun ⟨_, correct⟩ => Bool.false_ne_true
    ((correct (99, false)).symm.trans (correct (99, true)))

#print axioms compareAll
#print axioms one
#print axioms extract
#print axioms edge
#print axioms atPort
#print axioms changedKeys
#print axioms insufficientKey
end Local
