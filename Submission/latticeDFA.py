import copy
import sys

sys.path.insert(0, "../ChironCore/")
from lattice import Lattice, TransferFunction

class MovementDomain(Lattice):
    def __init__(self, data=None):
        self.data = set(data) if data else set()
    def __str__(self): return str(self.data)
    def isBot(self): return False 
    def isTop(self): return len(self.data) == 0
    def meet(self, other): return MovementDomain(self.data | other.data)
    def join(self, other): return MovementDomain(self.data & other.data)
    def __le__(self, other): return self.data <= other.data
    def __eq__(self, other): return self.data == other.data

class MovementTransferFunction(TransferFunction):
    def transferFunction(self, bb_in, bb):
        out_state = copy.deepcopy(bb_in) 
        for instr in getattr(bb, 'instrlist', []):
            node = instr[0] if isinstance(instr, tuple) and instr else instr
            if type(node).__name__ == 'AssignmentCommand':
                var = getattr(getattr(node, 'lvar', None), 'varname', None)
                if isinstance(var, str) and var.startswith(":"):
                    out_state[var] = MovementDomain({f"def_{id(node)}"})
        num_branches = 2
        if hasattr(bb, 'successors'): 
            num_branches = max(1, len(bb.successors))
        elif hasattr(bb, 'succ'): 
            num_branches = max(1, len(bb.succ))  
        return [copy.deepcopy(out_state) for _ in range(num_branches)]




class ForwardAnalysis:
    def __init__(self):
        self.transferFunctionInstance = MovementTransferFunction()
        self.type = "MoveTF"
    def initialize(self, bb, is_start): return {}
    def isEqual(self, a, b): return a == b
    def meet(self, preds):
        if not preds: return {}
        res = copy.deepcopy(preds[0])
        for p in preds[1:]:
            for v, dom in p.items():
                res[v] = res[v].meet(dom) if v in res else copy.deepcopy(dom)
        return res