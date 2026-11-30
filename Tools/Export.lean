import CryptoLib.Registry
import Lean.Util.FoldConsts

open Lean

namespace CryptoGraph

private def sourceParts : Name → List String
  | .anonymous => []
  | .str parent part => sourceParts parent ++ [part]
  | .num parent index => sourceParts parent ++ [toString index]

private def sourceHint (name : Name) : String :=
  String.intercalate "/" (sourceParts name) ++ ".lean"

private def kind : ConstantInfo → String
  | .axiomInfo _ => "axiom"
  | .thmInfo _ => "theorem"
  | .defnInfo _ => "definition"
  | .opaqueInfo _ => "opaque"
  | .quotInfo _ => "quotient"
  | .inductInfo _ => "inductive"
  | .ctorInfo _ => "constructor"
  | .recInfo _ => "recursor"

private def emit (file : IO.FS.Handle) (row : List (String × Json)) : IO Unit :=
  file.putStrLn (Json.mkObj row).compress

private def emitDecl (file : IO.FS.Handle) (env : Environment)
    (name : Name) (indexed : Bool) (types values : Array Name) : IO Unit := do
  let info := env.find? name
  let owner := (env.getModuleIdxFor? name).bind fun index => env.header.modules[index]?
  emit file [
    ("record", toJson "declaration"), ("name", toJson name.toString),
    ("module", toJson (owner.map fun entry => entry.module.toString)),
    ("kind", toJson (info.map kind)), ("roles", toJson (CryptoLib.roles env name)),
    ("indexed", toJson indexed), ("unsafe", toJson (info.map ConstantInfo.isUnsafe)),
    ("typeDeps", toJson (types.map Name.toString)), ("valueDeps", toJson (values.map Name.toString))]

def writeIndex (output profile scope : String) (roots : List String) : IO Unit := do
  let modules := roots.toArray.map String.toName
  let prefixes := (scope.splitOn ",").map String.toName
  let selected := fun (name : Name) => scope == "*" || prefixes.any (·.isPrefixOf name)
  initSearchPath (← findSysroot)
  let env ← importModules (modules.map fun name => { module := name }) {} (loadExts := false)
  IO.FS.withFile output .write fun file => do
    emit file [
      ("record", toJson "header"), ("schema", toJson (1 : Nat)),
      ("lean", toJson Lean.versionString), ("leanCommit", toJson Lean.githash),
      ("profile", toJson profile), ("scope", toJson scope), ("roots", toJson roots)]
    let mut count := 0
    let mut boundary : Std.HashSet Name := {}
    for index in [:env.header.modules.size] do
      let name := env.header.modules[index]!.module
      let data := env.header.moduleData[index]!
      emit file [
        ("record", toJson "module"), ("name", toJson name.toString),
        ("sourceHint", toJson (sourceHint name)),
        ("imports", toJson (data.imports.map fun item => item.module.toString))]
      if selected name then
        for declaration in data.constants do
          let owner := env.getModuleIdxFor? declaration.name
          if owner != some index then continue
          let some info := env.find? declaration.name | continue
          let types := info.type.getUsedConstants
          let values := (info.value? (allowOpaque := true)).map Expr.getUsedConstants |>.getD #[]
          for dep in types ++ values do
            let target := (env.getModuleIdxFor? dep).bind fun i => env.header.modules[i]?
            if (env.find? dep).isNone || !(target.any fun entry => selected entry.module) then
              boundary := boundary.insert dep
          emitDecl file env info.name true types values
          count := count + 1
    for name in boundary.toArray.qsort Name.quickLt do
      emitDecl file env name false #[] #[]
    emit file [
      ("record", toJson "end"), ("modules", toJson env.header.modules.size),
      ("declarations", toJson (count + boundary.size))]

end CryptoGraph

def main (args : List String) : IO Unit :=
  match args with
  | output :: profile :: scope :: root :: rest => CryptoGraph.writeIndex output profile scope (root :: rest)
  | _ => throw <| IO.userError
      "usage: lean --run Tools/Export.lean OUT.ndjson PROFILE MODULE_PREFIXES ROOT_MODULE ..."
