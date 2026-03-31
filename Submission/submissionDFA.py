import re
import networkx as nx
from networkx.drawing.nx_pydot import to_pydot
import copy
import sys

sys.path.insert(0, "../ChironCore/")
import dataFlowAnalysis as DFA
from lattice import *

class MovementDomain(Lattice):
    def __init__(self, data=None):
        self.data = set(data) if data is not None else set()
    def __str__(self): return str(self.data)
    def isBot(self): return False 
    def isTop(self): return len(self.data) == 0
    def meet(self, other): return MovementDomain(self.data.union(other.data))
    def join(self, other): return MovementDomain(self.data.intersection(other.data))
    def __le__(self, other): return self.data.issubset(other.data)
    def __eq__(self, other): return self.data == other.data

class MovementTransferFunction(TransferFunction):
    def __init__(self):
        pass

    def transferFunction(self, currBBIN, currBB):
        outState = copy.deepcopy(currBBIN)
        if hasattr(currBB, 'instrlist'):
            for instr in currBB.instrlist:
                if isinstance(instr, tuple) and len(instr) > 0:
                    ast_node = instr[0]
                    if type(ast_node).__name__ == 'AssignmentCommand':
                        if hasattr(ast_node, 'lvar') and hasattr(ast_node.lvar, 'varname'):
                            varName = ast_node.lvar.varname
                            if isinstance(varName, str) and varName.startswith(":"):
                                unique_def_id = f"def_{id(ast_node)}"
                                outState[varName] = MovementDomain({unique_def_id})
                                
        num_branches = 2 
        if hasattr(currBB, 'successors'): num_branches = max(1, len(currBB.successors))
        elif hasattr(currBB, 'succ'): num_branches = max(1, len(currBB.succ))
        return [copy.deepcopy(outState) for _ in range(num_branches)]

class ForwardAnalysis():
    def __init__(self):
        self.transferFunctionInstance = MovementTransferFunction()
        self.type = "MoveTF"
    def initialize(self, currBB, isStartNode): return {}
    def isEqual(self, dA, dB): return dA == dB
    def meet(self, predList):
        if not predList: return {}
        meetVal = copy.deepcopy(predList[0])
        for predState in predList[1:]:
            for var, domainObj in predState.items():
                if var in meetVal: meetVal[var] = meetVal[var].meet(domainObj)
                else: meetVal[var] = copy.deepcopy(domainObj)
        return meetVal

def optimizeUsingDFA(irHandler):
    # ==========================================
    # PHASE 3: REACHING DEFINITIONS (DFA)
    # ==========================================
    dfaIntrp = DFA.DataFlowAnalysis(irHandler)
    my_analysis = ForwardAnalysis()
    if hasattr(dfaIntrp, 'forwardAnalysis'): dfaIntrp.forwardAnalysis = my_analysis
    elif hasattr(dfaIntrp, 'analysis'): dfaIntrp.analysis = my_analysis
    bbIn, bbOut = dfaIntrp.worklistAlgorithm(irHandler.cfg)

    # ==========================================
    # PHASE 4: DATA DEPENDENCE GRAPH (DDG)
    # ==========================================
    print("\n>>> 🕸️ BUILDING DATA DEPENDENCE GRAPH (DDG)...")
    pdg = nx.DiGraph()
    block_to_nodes = {}
    node_order = []

    for block in irHandler.cfg.nodes():
        block_name = getattr(block, 'name', str(block))
        block_to_nodes[block_name] = []
        
        if not hasattr(block, 'instrlist'): continue
        
        state_data = None
        for key in [block, getattr(block, 'name', None), str(getattr(block, 'name', ''))]:
            if key in bbIn:
                state_data = bbIn[key]
                break
                
        if isinstance(state_data, list) and len(state_data) > 0: state_data = state_data[0]
            
        curr_state = {}
        if state_data and hasattr(state_data, 'items'):
            for var, domain in state_data.items(): curr_state[var] = set(domain.data)

        for instr in block.instrlist:
            ast_node = instr[0] if isinstance(instr, tuple) and len(instr) > 0 else instr
            if ast_node is None: continue
            
            node_str = str(ast_node)
            node_id = f"def_{id(ast_node)}"
            
            block_to_nodes[block_name].append(node_id)
            node_order.append(node_id)
            
            is_assign = False
            lhs_var = None
            if type(ast_node).__name__ == 'AssignmentCommand':
                is_assign = True
                if hasattr(ast_node, 'lvar') and hasattr(ast_node.lvar, 'varname'):
                    lhs_var = ast_node.lvar.varname

            pdg.add_node(node_id, label=node_str, is_assign=is_assign, lhs_var=lhs_var)
            
            all_vars_in_str = set(re.findall(r':[a-zA-Z0-9_]+', node_str))
            for var in all_vars_in_str:
                if var == lhs_var and node_str.count(var) == 1: continue 
                if var in curr_state:
                    for reach_def in curr_state[var]:
                        pdg.add_edge(reach_def, node_id, label=var, type="data")

            if lhs_var and isinstance(lhs_var, str) and lhs_var.startswith(":"):
                curr_state[lhs_var] = {node_id}

    # ==========================================
    # PHASE 5: PROGRAM DEPENDENCE GRAPH (PDG) 
    # ==========================================
    print(">>> 🏗️ UPGRADING TO PROGRAM DEPENDENCE GRAPH (PDG)...")
    edges_drawn = 0

    # TIER 1: CFG Successor Mapping
    for block in irHandler.cfg.nodes():
        block_name = str(getattr(block, 'name', block))
        if block_name not in block_to_nodes or len(block_to_nodes[block_name]) == 0: continue
        
        # Dynamically hunt for the framework's internal successor attribute
        succs = []
        for attr in ['successors', 'succ', 'next_blocks', 'outgoing', 'children']:
            if hasattr(block, attr):
                val = getattr(block, attr)
                if isinstance(val, list): 
                    succs = val
                    break
        
        # If a block branches into multiple paths, its final instruction controls them
        if len(succs) > 1:
            cond_node = block_to_nodes[block_name][-1]
            orig_label = pdg.nodes[cond_node].get('label', '')
            
            if not orig_label.startswith("if ") and not orig_label.startswith("repeat "):
                pdg.nodes[cond_node]['label'] = f"[Branch] {orig_label}"
            
            for s in succs:
                s_name = str(getattr(s, 'name', s))
                if s_name in block_to_nodes:
                    for target_node in block_to_nodes[s_name]:
                        pdg.add_edge(cond_node, target_node, type="control")
                        edges_drawn += 1

    # TIER 2: Syntax-Aware Fallback (If the framework hides its CFG edges entirely)
    if edges_drawn == 0:
        active_cond = None
        for node_id in node_order:
            label = pdg.nodes[node_id].get('label', '')
            is_assign = pdg.nodes[node_id].get('is_assign')
            
            # Identify purely evaluative boolean instructions
            if not is_assign and any(op in label for op in ['>', '<', '==', '!=', 'True', 'False']):
                active_cond = node_id
                pdg.nodes[node_id]['label'] = f"[Branch] {label}"
                continue
            
            # Link the active condition to the subsequent assignments
            if active_cond and is_assign:
                pdg.add_edge(active_cond, node_id, type="control")
                edges_drawn += 1

    print(f"    [+] Successfully mapped and drew {edges_drawn} Control edges!")

    # ==========================================
    # PHASE 6: CLI-CONFIGURABLE DUAL SLICER
    # ==========================================
    print("\n>>> ✂️ EXECUTING OTTENSTEIN SLICE...")
    
    if len(pdg.nodes) > 0:
        
        # ---------------------------------------------------------
        # ⚙️ COMMAND LINE ARGUMENT PARSING
        # ---------------------------------------------------------
        TARGET_VAR = None
        TARGET_LINE = None
        IS_FORWARD = False

        # Parse Forward Slicing Flags first
        if "--forward-slice-var" in sys.argv:
            idx = sys.argv.index("--forward-slice-var")
            if idx + 1 < len(sys.argv): 
                TARGET_VAR = sys.argv[idx + 1]
                IS_FORWARD = True
                
        if "--forward-slice-line" in sys.argv:
            idx = sys.argv.index("--forward-slice-line")
            if idx + 1 < len(sys.argv):
                try: 
                    TARGET_LINE = int(sys.argv[idx + 1])
                    IS_FORWARD = True
                except ValueError: print("⚠️ WARNING: --forward-slice-line must be an integer.")

        # If no forward flags, check for normal backward slicing flags
        if not IS_FORWARD:
            if "--slice-var" in sys.argv:
                idx = sys.argv.index("--slice-var")
                if idx + 1 < len(sys.argv): TARGET_VAR = sys.argv[idx + 1]
                    
            if "--slice-line" in sys.argv:
                idx = sys.argv.index("--slice-line")
                if idx + 1 < len(sys.argv):
                    try: TARGET_LINE = int(sys.argv[idx + 1])
                    except ValueError: pass

        instruction_map = {i + 1: node_id for i, node_id in enumerate(node_order)}
        
        print("\n--- EXECUTABLE INSTRUCTION MAP ---")
        for line_num, n_id in instruction_map.items():
            lbl = pdg.nodes[n_id].get('label', '')
            print(f"  Line {line_num}: {lbl}")
        print("----------------------------------\n")

        slicing_criterion = None
        target_name = ""

        # SCENARIO 1: User provided a specific Line Number
        if TARGET_LINE and TARGET_LINE in instruction_map:
            slicing_criterion = instruction_map[TARGET_LINE]
            target_name = pdg.nodes[slicing_criterion].get('label')
            
            is_assign = pdg.nodes[slicing_criterion].get('is_assign')
            lhs = pdg.nodes[slicing_criterion].get('lhs_var')
            
            if TARGET_VAR:
                if not is_assign:
                    print(f"❌ ERROR: Line {TARGET_LINE} is not an assignment. Cannot slice on '{TARGET_VAR}'.")
                    return irHandler.ir
                if lhs != TARGET_VAR:
                    print(f"❌ ERROR: Line {TARGET_LINE} assigns to '{lhs}', not '{TARGET_VAR}'. Aborting.")
                    return irHandler.ir
            else:
                if not is_assign or not lhs:
                    print(f"❌ ERROR: Line {TARGET_LINE} does not assign to a variable. Aborting.")
                    return irHandler.ir
                TARGET_VAR = lhs
                
        # SCENARIO 2: User only provided the Variable
        elif TARGET_VAR:
            # For forward slicing, we usually want the FIRST instance of the variable
            # For backward slicing, we usually want the LAST instance
            search_order = node_order if IS_FORWARD else reversed(node_order)
            for node_id in search_order:
                attrs = pdg.nodes[node_id]
                if attrs.get('is_assign') and attrs.get('lhs_var') == TARGET_VAR:
                    slicing_criterion = node_id
                    target_name = attrs.get('label')
                    break # Stop at the first match for forward, last match for backward
                    
        # SCENARIO 3: Auto-select (Defaults to Backward Slicing)
        else:
            print("⚠️ No CLI arguments provided. Auto-selecting final variable for backward slice...")
            priority_vars = [':z', ':w', ':y', ':x', ':p']
            for target in priority_vars:
                for node_id in reversed(node_order):
                    attrs = pdg.nodes[node_id]
                    if attrs.get('is_assign') and attrs.get('lhs_var') == target:
                        slicing_criterion = node_id
                        target_name = attrs.get('label')
                        TARGET_VAR = target
                        break
                if slicing_criterion: break

        if not slicing_criterion:
            print(f"❌ Could not find a valid slicing criterion.")
            return irHandler.ir

        actual_line = node_order.index(slicing_criterion) + 1
        print(f"🎯 CRITERION LOCKED: Line {actual_line} [{target_name}]")
        
        # ---------------------------------------------------------
        # 🧠 THE CORE ALGORITHM SWITCH
        # ---------------------------------------------------------
        if IS_FORWARD:
            slice_nodes = nx.descendants(pdg, slicing_criterion)
            slice_title = "FORWARD SLICE (TAINT ANALYSIS)"
            output_filename = "forward_sliced_program.tl"
        else:
            slice_nodes = nx.ancestors(pdg, slicing_criterion)
            slice_title = "BACKWARD SLICE"
            output_filename = "sliced_program.tl"
            
        slice_nodes.add(slicing_criterion)
        
        print("\n" + "="*50)
        print(f"  🔪 {slice_title} FOR {TARGET_VAR} ({len(slice_nodes)} instructions) 🔪  ")
        print("="*50)
        
        sorted_slice = sorted(list(slice_nodes), key=lambda x: node_order.index(x))
        
        try:
            with open(output_filename, "w") as f:
                f.write(f"// Automatically generated {slice_title.lower()} for {TARGET_VAR} at Line {actual_line}\n")
                
                for node_id in sorted_slice:
                    line_num = node_order.index(node_id) + 1
                    label = pdg.nodes[node_id].get('label', node_id)
                    
                    prefix = f"  📍 Line {line_num}: " if node_id == slicing_criterion else f"  │  Line {line_num}: "
                    print(f"{prefix}{label}")
                    
                    clean_label = label.replace("[Branch] ", "")
                    f.write(f"{clean_label}\n")
                    
            print("="*50)
            print(f">>> 💾 SLICED CODE SAVED TO: {output_filename}\n")
        except Exception as e:
            print(f"❌ Failed to save slice to file: {e}")
            
    else:
        print("❌ Graph is empty, cannot perform slice.")

    return irHandler.ir