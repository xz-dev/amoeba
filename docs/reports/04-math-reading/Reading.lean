/- A small proof appendix, not an Amoeba implementation. Lean 4.36.0 (Init only).
   Batches are finite lists. A fee is a total pure function into mathematical integers. -/
namespace Reading
variable {X : Type}

def Separable (F : List X → Int) : Prop :=
  ∀ u v, F (u ++ v) + F [] = F u + F v

-- No invariant or intended fee formula is supplied by the reader.
theorem localToGlobal {F G : List X → Int} (hf : Separable F) (hg : Separable G) :
    (∀ xs, F xs = G xs) ↔ F [] = G [] ∧ ∀ x, F [x] = G [x] :=
  ⟨fun h => ⟨h [], fun x => h [x]⟩,
   fun h => List.rec (motive := fun xs => F xs = G xs) h.1 fun x xs ih =>
     have f : F (x :: xs) + F [] = F [x] + F xs := hf [x] xs
     have g : G (x :: xs) + G [] = G [x] + G xs := hg [x] xs
     have base := h.1
     have one := h.2 x
     by omega⟩

def total (fee : X → Int) (xs : List X) : Int := (xs.map fee).sum

theorem totalLaw (fee : X → Int) : Separable (total fee) :=
  fun u v => by simp [total]

-- The structural translation of a pure initial charge minus per-item refunds.
def actual (h : X → Bool) (xs : List X) : Int :=
  8 * (xs.length : Int) - total (fun x => if h x then 8 else 0) xs

def required (free : X → Bool) (xs : List X) : Int :=
  total (fun x => if free x then 0 else 8) xs

theorem actualLaw (h : X → Bool) : Separable (actual h) :=
  fun u v => by
    simp [actual, total, Int.mul_add]
    omega

-- Recover the base and single-item contribution directly from F.
def extracted (F : List X → Int) (xs : List X) : Int :=
  F [] + total (fun x => F [x] - F []) xs

theorem extractedLaw (F : List X → Int) : Separable (extracted F) :=
  fun u v => by
    simp [extracted, total]
    omega

theorem recover {F : List X → Int} (hf : Separable F) : ∀ xs, F xs = extracted F xs :=
  (localToGlobal hf (extractedLaw F)).mpr
    ⟨by simp [extracted, total], fun x => by
      simp [extracted, total]
      omega⟩

theorem flags : ∀ a b : Bool,
    ((8 : Int) - (if a then 8 else 0) = (if b then 0 else 8)) ↔ a = b := by decide

-- Exact local obligation left by connecting an independent implementation to a design.
theorem binding (h free : X → Bool) :
    (∀ xs, actual h xs = required free xs) ↔ ∀ x, h x = free x :=
  have one : ∀ x, (actual h [x] = required free [x]) ↔ h x = free x :=
    fun x => by simpa [actual, required, total] using flags (h x) (free x)
  (localToGlobal (actualLaw h) (show Separable (required free) from totalLaw _)).trans
    ⟨fun ok x => (one x).mp (ok.2 x),
     fun ok => ⟨by simp [actual, required, total], fun x => (one x).mpr (ok x)⟩⟩

def perOrder (x : Nat) : Bool := decide (100 ≤ x)
def perBatch (xs : List Nat) : Int :=
  if xs.sum ≥ 100 then 0 else 8 * (xs.length : Int)

theorem wrongBoundary :
    actual (fun x : Nat => decide (100 < x)) [100] ≠ required perOrder [100] := by decide

theorem wrongDecomposition : ¬ Separable perBatch :=
  fun h => (show perBatch ([60] ++ [60]) + perBatch [] ≠ perBatch [60] + perBatch [60]
    from by decide) (h [60] [60])

#print axioms wrongBoundary
#print axioms wrongDecomposition
#print axioms extractedLaw
#print axioms recover
#print axioms flags
#print axioms binding
#print axioms localToGlobal
#print axioms totalLaw
#print axioms actualLaw
end Reading
