import sys
import os
import json
import time
import re
import networkx as nx
from collections import defaultdict

def generate_interactive_trace(sys_args, ir_handler, pdg, node_order):
    print("running dynamic trace and source mapping...")
    
    # find source file
    tl_file = next((arg for arg in sys_args if arg.endswith('.tl')), None)
    
    if tl_file and os.path.exists(tl_file):
        with open(tl_file, 'r') as f:
            code_lines = [line.rstrip() for line in f.readlines()]
    else:
        code_lines = ["// error: original .tl file not found."]

    # fuzzy matcher
    node_to_src = {}
    for u, attrs in pdg.nodes(data=True):
        lbl = attrs.get('label', '')
        if "[Branch]" in lbl or "__rep" in lbl: continue
        
        tokens = set(re.findall(r'[a-zA-Z0-9_+-><=]+', lbl))
        if not tokens: continue
        
        for idx, txt in enumerate(code_lines):
            line_tokens = set(re.findall(r'[a-zA-Z0-9_+-><=]+', txt))
            if tokens.issubset(line_tokens):
                node_to_src[u] = idx + 1
                break

    # map slices
    slice_data = defaultdict(set)
    for u in pdg.nodes():
        src_line = node_to_src.get(u)
        if not src_line: continue
        
        try:
            deps = nx.ancestors(pdg, u) | {u}
            for dep in deps:
                if dep in node_to_src:
                    slice_data[src_line].add(node_to_src[dep])
        except Exception: pass
            
    slice_json = {k: list(v) for k, v in slice_data.items()}

    # run headless interpreter
    svg_elements = []
    try:
        from interpreter import ConcreteInterpreter
        
        input_dict = {}
        if "-d" in sys_args:
            input_dict = json.loads(sys_args[sys_args.index("-d") + 1])
            
        inptr = ConcreteInterpreter(ir_handler, None)
        inptr.initProgramContext(input_dict)
        inptr.pc = 0
        end_time = time.time() + 15 
        
        try:
            screen = inptr.trtl.getscreen()
            screen.tracer(0) 
            inptr.trtl.hideturtle()
        except Exception: pass
        
        while time.time() <= end_time and inptr.pc < len(ir_handler.ir):
            instr = ir_handler.ir[inptr.pc]
            node = instr[0] if isinstance(instr, tuple) and instr else instr
            u = f"def_{id(node)}"
            
            src_line = node_to_src.get(u)
            start_pos = inptr.trtl.pos()
            is_down = inptr.trtl.isdown()
            
            term = inptr.interpret()
            end_pos = inptr.trtl.pos()
            
            if is_down and (start_pos != end_pos):
                sx1, sy1 = 400 + start_pos[0], 400 - start_pos[1]
                sx2, sy2 = 400 + end_pos[0], 400 - end_pos[1]
                
                stroke_id = f'id="svg-line-{src_line}" onclick="highlightSlice({src_line})"' if src_line else ''
                cls = 'turtle-line active-clickable' if src_line else 'turtle-line'
                svg_elements.append(f'<line x1="{sx1}" y1="{sy1}" x2="{sx2}" y2="{sy2}" stroke="white" stroke-width="3" stroke-linecap="round" class="{cls}" {stroke_id} />')
                                    
            if term: break
            
        try:
            inptr.trtl.clear()
            inptr.trtl.penup()
            inptr.trtl.home()
            inptr.trtl.setheading(90)
            inptr.trtl.pendown()
            inptr.trtl.showturtle()
            inptr.trtl.getscreen().tracer(1)
        except Exception: pass
        
    except Exception as e:
        print(f"dynamic trace failed: {e}")

    # build html file
    html = f"""<!DOCTYPE html>
<html>
<head>
    <title>Chiron Visual Slicer</title>
    <style>
        body {{ background: #1e1e1e; color: #d4d4d4; font-family: monospace; display: flex; height: 100vh; margin: 0; }}
        #canvas-panel {{ flex: 1; background: #252526; display: flex; flex-direction: column; align-items: center; justify-content: center; }}
        #svg-container {{ width: 800px; height: 800px; background: #1e1e1e; transform: scale(0.8); cursor: pointer; }}
        .turtle-line {{ transition: 0.2s; }}
        .active-clickable:hover {{ stroke: #ffb86c; stroke-width: 6; }}
        #code-panel {{ flex: 1; padding: 40px; overflow-y: auto; }}
        .line {{ padding: 4px 10px; font-size: 14px; white-space: pre; border-left: 4px solid transparent; }}
        .lineno {{ color: #858585; margin-right: 15px; border-right: 1px solid #444; padding-right: 15px; }}
        .target-line {{ background: #004a00; color: #4af626; border-left-color: #4af626; }}
        .slice-line {{ background: #4a2810; color: #ffb86c; border-left-color: #ffb86c; }}
        .active-svg {{ stroke: #4af626 !important; stroke-width: 5; }}
        .unrelated {{ opacity: 0.3; }}
    </style>
</head>
<body>
    <div id="canvas-panel">
        <svg id="svg-container" viewBox="0 0 800 800">{''.join(svg_elements)}</svg>
    </div>
    <div id="code-panel">
        {''.join([f'<div class="line" id="line-{i+1}"><span class="lineno">{str(i+1).zfill(2)}</span>{txt.replace("<","&lt;").replace(">","&gt;")}</div>' for i, txt in enumerate(code_lines)])}
    </div>
    <script>
        const sliceData = {json.dumps(slice_json)};
        function highlightSlice(tgt) {{
            document.querySelectorAll('.line').forEach(e => e.className = 'line unrelated');
            document.querySelectorAll('.turtle-line').forEach(e => e.classList.remove('active-svg'));
            if (!sliceData[tgt]) return;
            document.querySelectorAll('#svg-line-' + tgt).forEach(e => e.classList.add('active-svg'));
            sliceData[tgt].forEach(ln => {{
                let el = document.getElementById('line-' + ln);
                if(el) el.className = (ln === tgt) ? 'line target-line' : 'line slice-line';
            }});
        }}
    </script>
</body>
</html>"""
    
    with open("interactive_slicer.html", "w") as f:
        f.write(html)
    print("saved trace to interactive_slicer.html")