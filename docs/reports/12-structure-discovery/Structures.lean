-- Conditional mathematics only: not a semantics for .al, a history collector or an optimizer.
namespace Boundaries

-- If one discarded action never matters at any position, deleting them all preserves the reply.
theorem erase {A Y : Type} (keep : A → Bool) (answer : List A → Y)
    (one : ∀ u a v, keep a = false → answer (u ++ a :: v) = answer (u ++ v))
    (pre history : List A) :
    answer (pre ++ history) = answer (pre ++ history.filter keep) := by
  induction history generalizing pre with
  | nil => rfl
  | cons a v ih =>
    cases h : keep a with
    | false => simpa [List.filter, h] using (one pre a v h).trans (ih pre)
    | true => simpa [List.filter, h, List.append_assoc] using ih (pre ++ [a])

#print axioms erase

variable {X Y Z R M : Type}

-- A fixed one-way interface cannot identify rows with different residuals.
theorem necessary (f : X → Y → R) (send : X → M) (use : M → Y → R)
    (ok : ∀ x y, use (send x) y = f x y) (x x' : X) (h : send x = send x') :
    ∀ y, f x y = f x' y :=
  fun y => (ok x y).symm.trans ((congrArg (fun m => use m y) h).trans (ok x' y))

-- Two independent child messages determine the residual at the parent.
theorem combine (f : X → Y → Z → R) (x x' : X) (y y' : Y)
    (left : ∀ b z, f x b z = f x' b z) (right : ∀ a z, f a y z = f a y' z) :
    ∀ z, f x y z = f x' y' z :=
  fun z => (left y z).trans (right x' z)

#print axioms necessary
#print axioms combine
end Boundaries
