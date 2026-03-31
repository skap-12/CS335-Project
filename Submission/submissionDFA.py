import re
import networkx as nx
from networkx.drawing.nx_pydot import to_pydot
import copy
import sys
import math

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

        # =========================================================
        # 🌐 NEW FEATURE: GRAPHICAL CLICK-TO-SLICE DASHBOARD
        # =========================================================
        if "--html" in sys.argv:
            import json
            import time
            import os
            from interpreter import ConcreteInterpreter
            print(">>> 🌐 EXECUTING DYNAMIC TRACE & SOURCE MAPPING...")
            
            # --- 1. READ THE ORIGINAL .TL SOURCE CODE ---
            tl_file = None
            for arg in sys.argv:
                if arg.endswith('.tl'): 
                    tl_file = arg
                    break
            
            original_code = []
            if tl_file and os.path.exists(tl_file):
                with open(tl_file, 'r') as f:
                    original_code = [line.rstrip() for line in f.readlines()]
            else:
                original_code = ["// ERROR: Could not find original .tl file."]

            # --- 2. ROBUST FUZZY MATCHER (IR -> SOURCE) ---
            node_to_source = {}
            
            def match_source_line(lbl):
                if "[Branch]" in lbl or "__rep" in lbl: return None
                # Extract core tokens (ignoring syntax like colons or commas)
                tokens = set(re.findall(r'[a-zA-Z0-9_+-><=]+', lbl))
                if not tokens: return None
                
                for idx, txt in enumerate(original_code):
                    line_tokens = set(re.findall(r'[a-zA-Z0-9_+-><=]+', txt))
                    if tokens.issubset(line_tokens):
                        return idx + 1 # 1-based line number
                return None

            for n_id, attrs in pdg.nodes(data=True):
                label = attrs.get('label', '')
                matched_line = match_source_line(label)
                if matched_line:
                    node_to_source[n_id] = matched_line

            # --- 3. MERGE SLICES FOR ORIGINAL LINE NUMBERS ---
            slice_data = {}
            for n_id in pdg.nodes():
                src_line = node_to_source.get(n_id)
                if not src_line: continue
                
                try:
                    ancestors = nx.ancestors(pdg, n_id)
                    ancestors.add(n_id)
                    
                    mapped_ancestors = set()
                    for a in ancestors:
                        if a in node_to_source:
                            mapped_ancestors.add(node_to_source[a])
                            
                    if src_line not in slice_data:
                        slice_data[src_line] = set()
                    slice_data[src_line].update(mapped_ancestors)
                except Exception: pass
                
            # Convert sets to lists for JSON
            slice_data = {k: list(v) for k, v in slice_data.items()}

            # --- 4. RUN INTERPRETER (SUPPRESSING THE UI) ---
            svg_elements = []
            # --- 4. RUN THE REAL INTERPRETER (HEADLESS MODE) ---
            svg_elements = []
            try:
                input_dict = {}
                if "-d" in sys.argv:
                    idx = sys.argv.index("-d")
                    input_dict = json.loads(sys.argv[idx+1])
                    
                inptr = ConcreteInterpreter(irHandler, None)
                inptr.initProgramContext(input_dict)
                inptr.pc = 0
                end_time = time.time() + 15 
                
                # 🛑 NEW: Turn off animation to run instantly and invisibly
                try:
                    screen = inptr.trtl.getscreen()
                    screen.tracer(0) 
                    inptr.trtl.hideturtle()
                except Exception: pass
                
                while time.time() <= end_time:
                    current_pc = inptr.pc
                    if current_pc >= len(irHandler.ir): break
                        
                    instr = irHandler.ir[current_pc]
                    ast_node = instr[0] if isinstance(instr, tuple) and len(instr) > 0 else instr
                    node_id = f"def_{id(ast_node)}"
                    
                    src_line = node_to_source.get(node_id, None)
                    
                    start_pos = inptr.trtl.pos()
                    is_down = inptr.trtl.isdown()
                    
                    terminated = inptr.interpret()
                    end_pos = inptr.trtl.pos()
                    
                    if is_down and (start_pos != end_pos):
                        svg_x1 = 400 + start_pos[0]
                        svg_y1 = 400 - start_pos[1]
                        svg_x2 = 400 + end_pos[0]
                        svg_y2 = 400 - end_pos[1]
                        
                        stroke_id = f'id="svg-line-{src_line}" onclick="highlightSlice({src_line})"' if src_line else ''
                        css_class = 'turtle-line active-clickable' if src_line else 'turtle-line'
                        
                        svg_elements.append(f'<line x1="{svg_x1}" y1="{svg_y1}" x2="{svg_x2}" y2="{svg_y2}" '
                                            f'stroke="white" stroke-width="3" stroke-linecap="round" '
                                            f'class="{css_class}" {stroke_id} />')
                                            
                    if terminated: break
                    
                # 🟢 NEW: Gracefully restore the canvas without crashing Tkinter
                try:
                    inptr.trtl.clear()         # Erase the invisible ink
                    inptr.trtl.penup()
                    inptr.trtl.home()          # Teleport back to center
                    inptr.trtl.setheading(90)  # Face upward (Chiron standard)
                    inptr.trtl.pendown()
                    inptr.trtl.showturtle()
                    
                    screen = inptr.trtl.getscreen()
                    screen.tracer(1)           # Turn animation back on
                except Exception: pass
                
            except Exception as e:
                print(f"⚠️ Dynamic Trace Failed: {e}")

            # --- 5. BUILD THE HTML ---
            html_content = f"""
            <!DOCTYPE html>
            <html>
            <head>
                <title>Chiron Visual Slicer</title>
                <style>
                    body {{ background-color: #1e1e1e; color: #d4d4d4; font-family: 'Consolas', monospace; margin: 0; display: flex; height: 100vh; overflow: hidden; }}
                    #canvas-panel {{ flex: 1; background: #252526; display: flex; flex-direction: column; align-items: center; justify-content: center; border-right: 2px solid #333; }}
                    #svg-container {{ width: 800px; height: 800px; background: #1e1e1e; border-radius: 8px; box-shadow: inset 0 0 20px rgba(0,0,0,0.8); cursor: crosshair; transform: scale(0.8); }}
                    .turtle-line {{ transition: all 0.2s ease; cursor: pointer; }}
                    .active-clickable:hover {{ stroke: #ffb86c; stroke-width: 6; }}
                    #code-panel {{ flex: 1; padding: 40px; overflow-y: auto; }}
                    h2 {{ color: #569cd6; margin-top: 0; }}
                    p {{ color: #858585; }}
                    .line {{ padding: 4px 10px; border-radius: 4px; transition: all 0.2s ease; border-left: 4px solid transparent; white-space: pre; font-size: 14px; }}
                    .lineno {{ color: #858585; padding-right: 15px; user-select: none; border-right: 1px solid #444; margin-right: 15px; }}
                    
                    /* Active Highlight Colors */
                    .target-line {{ background: #004a00 !important; color: #4af626; font-weight: bold; border-left: 4px solid #4af626; }}
                    .slice-line {{ background: #4a2810 !important; color: #ffb86c; border-left: 4px solid #ffb86c; }}
                    .active-svg {{ stroke: #4af626 !important; stroke-width: 5; z-index: 10; }}
                    .unrelated {{ opacity: 0.3; }}
                </style>
            </head>
            <body>
                <div id="canvas-panel">
                    <h3 style="color: #569cd6; margin-bottom: 20px;">Dynamic Execution Output</h3>
                    <p style="margin-bottom: 30px;">Click the exact stroke to slice the code!</p>
                    <svg id="svg-container" viewBox="0 0 800 800">
                        {''.join(svg_elements)}
                    </svg>
                </div>
                <div id="code-panel">
                    <h2>🔪 Original Source Code</h2>
                    <div id="code-container">
            """

            for i, line_text in enumerate(original_code):
                line_num = i + 1
                clean_text = line_text.replace("<", "&lt;").replace(">", "&gt;")
                html_content += f'<div class="line" id="line-{line_num}"><span class="lineno">{str(line_num).zfill(2)}</span>{clean_text}</div>\n'

            html_content += f"""
                    </div>
                </div>
                <script>
                    const sliceData = {json.dumps(slice_data)};
                    
                    function highlightSlice(targetLine) {{
                        document.querySelectorAll('.line').forEach(el => el.className = 'line unrelated');
                        document.querySelectorAll('.turtle-line').forEach(el => el.classList.remove('active-svg'));

                        const slice = sliceData[targetLine];
                        if (!slice) return;

                        document.querySelectorAll('#svg-line-' + targetLine).forEach(el => el.classList.add('active-svg'));

                        slice.forEach(lineNum => {{
                            const el = document.getElementById('line-' + lineNum);
                            if (el) {{
                                if (lineNum === targetLine) el.className = 'line target-line';
                                else el.className = 'line slice-line';
                            }}
                        }});
                    }}
                </script>
            </body>
            </html>
            """
            
            with open("interactive_slicer.html", "w") as f:
                f.write(html_content)
            print(">>> ✅ SAVED TO: interactive_slicer.html")
            print("========================================\n")
            return irHandler.ir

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
