import sys
import networkx as nx

sys.path.insert(0, "../ChironCore/")
import dataFlowAnalysis as DFA

from latticeDFA import ForwardAnalysis
from graphBuilder import build_pdg
from htmlTracer import generate_interactive_trace

def optimizeUsingDFA(irHandler):
    print("running dfa phase...")
    dfa = DFA.DataFlowAnalysis(irHandler)
    analysis = ForwardAnalysis()
    
    if hasattr(dfa, 'forwardAnalysis'): dfa.forwardAnalysis = analysis
    else: dfa.analysis = analysis
        
    bb_in, _ = dfa.worklistAlgorithm(irHandler.cfg)

    print("building pdg...")
    pdg, node_order = build_pdg(irHandler, bb_in)
    
    if not pdg.nodes:
        print("graph empty. aborting slice.")
        return irHandler.ir

    # map instructions for easy lookup
    instr_map = {i + 1: u for i, u in enumerate(node_order)}
    
    # args parsing
    args = sys.argv
    target_var = None
    target_line = None
    is_forward = False

    if "--html" in args:
        generate_interactive_trace(args, irHandler, pdg, node_order)

    if "--forward-slice-var" in args:
        target_var = args[args.index("--forward-slice-var") + 1]
        is_forward = True
    elif "--forward-slice-line" in args:
        target_line = int(args[args.index("--forward-slice-line") + 1])
        is_forward = True
    elif "--slice-var" in args:
        target_var = args[args.index("--slice-var") + 1]
    elif "--slice-line" in args:
        target_line = int(args[args.index("--slice-line") + 1])

    # find criterion node
    criterion = None
    if target_line and target_line in instr_map:
        criterion = instr_map[target_line]
        target_var = pdg.nodes[criterion].get('lhs_var', 'unknown')
    elif target_var:
        search_space = node_order if is_forward else reversed(node_order)
        for u in search_space:
            if pdg.nodes[u].get('is_assign') and pdg.nodes[u].get('lhs_var') == target_var:
                criterion = u
                break
    else:
        # fallback: find last assignment
        for u in reversed(node_order):
            if pdg.nodes[u].get('is_assign'):
                criterion = u
                target_var = pdg.nodes[u].get('lhs_var')
                break

    if not criterion:
        print("could not find valid slicing criterion.")
        return irHandler.ir

    actual_line = node_order.index(criterion) + 1
    print(f"executing {'forward' if is_forward else 'backward'} slice on {target_var} at line {actual_line}...")

    # compute slice
    if is_forward:
        slice_nodes = nx.descendants(pdg, criterion) | {criterion}
        out_file = "forward_sliced_program.tl"
    else:
        slice_nodes = nx.ancestors(pdg, criterion) | {criterion}
        out_file = "sliced_program.tl"
        
    sorted_slice = sorted(list(slice_nodes), key=lambda x: node_order.index(x))

    # save output
    with open(out_file, "w") as f:
        for u in sorted_slice:
            lbl = pdg.nodes[u].get('label', u).replace("[Branch] ", "")
            f.write(f"{lbl}\n")
            
    print(f"done. saved to {out_file}")
    return irHandler.ir