import re
import networkx as nx
from collections import defaultdict

def build_pdg(ir_handler, bb_in):
    pdg = nx.DiGraph()
    block_nodes = defaultdict(list)
    node_order = []

    # 1. construct data dependence graph (ddg)
    for bb in ir_handler.cfg.nodes():
        b_name = getattr(bb, 'name', str(bb))
        
        # extract state safely
        state = None
        for k in [bb, b_name, str(b_name)]:
            if k in bb_in:
                state = bb_in[k][0] if isinstance(bb_in[k], list) else bb_in[k]
                break
                
        curr_state = {v: set(d.data) for v, d in state.items()} if state else {}

        for instr in getattr(bb, 'instrlist', []):
            node = instr[0] if isinstance(instr, tuple) and instr else instr
            if not node: continue
            
            u = f"def_{id(node)}"
            lbl = str(node)
            
            block_nodes[b_name].append(u)
            node_order.append(u)
            
            is_assign = type(node).__name__ == 'AssignmentCommand'
            lhs = getattr(getattr(node, 'lvar', None), 'varname', None) if is_assign else None
            
            pdg.add_node(u, label=lbl, is_assign=is_assign, lhs_var=lhs)
            
            vars_used = set(re.findall(r':[a-zA-Z0-9_]+', lbl))
            for v in vars_used:
                if v == lhs and lbl.count(v) == 1: continue 
                if v in curr_state:
                    for r_def in curr_state[v]:
                        pdg.add_edge(r_def, u, type="data")

            if is_assign and isinstance(lhs, str) and lhs.startswith(":"):
                curr_state[lhs] = {u}

    # 2. upgrade to program dependence graph (pdg)
    edges_drawn = 0
    for bb in ir_handler.cfg.nodes():
        b_name = getattr(bb, 'name', str(bb))
        if not block_nodes[b_name]: continue
        
        # check branching
        succs = getattr(bb, 'successors', getattr(bb, 'succ', getattr(bb, 'next_blocks', getattr(bb, 'outgoing', []))))
        if len(succs) > 1:
            cond_u = block_nodes[b_name][-1]
            orig_lbl = pdg.nodes[cond_u].get('label', '')
            
            if not orig_lbl.startswith(("if ", "repeat ")):
                pdg.nodes[cond_u]['label'] = f"[Branch] {orig_lbl}"
            
            for s in succs:
                s_name = getattr(s, 'name', str(s))
                for target_v in block_nodes.get(s_name, []):
                    pdg.add_edge(cond_u, target_v, type="control")
                    edges_drawn += 1

    # syntax fallback
    if edges_drawn == 0:
        active_cond = None
        for u in node_order:
            lbl = pdg.nodes[u].get('label', '')
            is_assign = pdg.nodes[u].get('is_assign')
            
            if not is_assign and any(op in lbl for op in ['>', '<', '==', '!=', 'True', 'False']):
                active_cond = u
                pdg.nodes[u]['label'] = f"[Branch] {lbl}"
                continue
            
            if active_cond and is_assign:
                pdg.add_edge(active_cond, u, type="control")

    return pdg, node_order