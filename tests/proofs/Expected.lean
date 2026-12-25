import Generated

open Amoeba
namespace Expected

def zeroBudget : Prop := ∀ responses : Nat → Response, run 0 responses = (responses 0, 1)
def countBounds : Prop := ∀ (r : Nat) (responses : Nat → Response),
  1 ≤ (run r responses).2 ∧ (run r responses).2 ≤ r + 1
def refusalR2 : Prop := entry (fun i => if i = 0 then .D else .S) = (.D, 1)
def successR3 : Prop := entry (fun i => if i < 3 then .T else .S) = (.S, 4)

end Expected
