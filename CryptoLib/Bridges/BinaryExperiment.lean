import CryptoLib.Models.BinaryExperiment
import CryptoLib.Math.TwoSamples

namespace CryptoLib.BinaryExperiment

@[crypto_bridge]
theorem secrecy_of_swapCoupling (game : Experiment) (h : SwapCoupling game) :
    ExactSecrecy game := by
  obtain ⟨h₀, h₁⟩ := h
  unfold ExactSecrecy samples
  rw [← h₀, ← h₁]
  exact Math.perm_swap_pair _ _

end CryptoLib.BinaryExperiment
