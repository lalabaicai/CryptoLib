import Init.Data.List.Perm

namespace CryptoLib.Math

/-- Swapping two observations preserves the list of observations up to permutation. -/
theorem perm_swap_pair {α : Type u} (a b : α) : [a, b].Perm [b, a] :=
  List.Perm.swap b a []

end CryptoLib.Math
