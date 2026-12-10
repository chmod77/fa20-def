import ghidra.app.script.GhidraScript;
import ghidra.app.decompiler.*;
import ghidra.program.model.address.*;
import ghidra.program.model.listing.*;
import ghidra.program.model.pcode.*;
import java.nio.file.*;
import java.io.*;
import java.util.*;

/* Exact (untruncated) SSA dependency summaries for every function, for inter-procedural slicing.
   For each STORE / CALL argument / RETURN / CBRANCH the full set of leaf sources is emitted:
     R:addr:sz   RAM load from a constant address (GBR resolved via gbr-map.tsv)
     K:addr:sz   ROM (calibration/constant) load from a constant address < 0x180000
     A<i>        function parameter slot i
     P<i>+off:sz load through parameter i (+const offset)
     S:off       stack slot (address-taken local, written by STORE or callee out-pointer)
     C:<site>    output of the call at <site> (calls list gives target + descriptor)
     X           load through a non-constant, non-parameter pointer (index deps follow as I:...)
   Each leaf is suffixed by '/ops' : the set of arithmetic opcodes on the path (comma-free mnemonic list
   joined by '.') is NOT tracked here (see dataflow.jsonl for expressions); this file is for reachability.
   Args: outJSONL gbrTSV */
public class DumpDeps extends GhidraScript {
  DecompInterface di; Map<Long,Long> gbr=new HashMap<>();
  Function fn; Map<Varnode,Set<String>> memo=new HashMap<>();
  static final int GBR=0x104, SP=0x3c;

  Long cval(Varnode p,int dep){
    if(p==null||dep>200)return null;
    if(p.isConstant())return p.getOffset();
    if(p.isRegister()&&p.getDef()==null&&p.getOffset()==GBR)return gbr.get(fn.getEntryPoint().getOffset());
    if(p.isAddress()&&!p.getAddress().isStackAddress()&&p.getOffset()<0x180000){try{ /* ROM is immutable: ignore INDIRECT chains */
      if(p.getSize()==2)return (long)getShort(toAddr(p.getOffset()))&0xffffL;
      if(p.getSize()==1)return (long)getByte(toAddr(p.getOffset()))&0xffL;
      return (long)getInt(toAddr(p.getOffset()))&0xffffffffL;}catch(Exception e){return null;}}
    PcodeOp d=p.getDef(); if(d==null)return null;
    switch(d.getOpcode()){
      case PcodeOp.COPY: case PcodeOp.CAST: case PcodeOp.INT_ZEXT: case PcodeOp.INDIRECT: return cval(d.getInput(0),dep+1);
      case PcodeOp.INT_SEXT:{Long x=cval(d.getInput(0),dep+1); if(x==null)return null; int sz=d.getInput(0).getSize(); long m=1L<<(sz*8); if(x>=m/2)x-=m; return x&0xffffffffL;}
      case PcodeOp.PTRSUB: case PcodeOp.INT_ADD:{Long a=cval(d.getInput(0),dep+1),b=cval(d.getInput(1),dep+1); return a!=null&&b!=null?(a+b)&0xffffffffL:null;}
      case PcodeOp.PTRADD:{Long a=cval(d.getInput(0),dep+1),b=cval(d.getInput(1),dep+1),c=cval(d.getInput(2),dep+1); return a!=null&&b!=null&&c!=null?(a+b*c)&0xffffffffL:null;}
      case PcodeOp.LOAD:{Long a=cval(d.getInput(1),dep+1); if(a==null||a>=0x180000)return null; try{
        int sz=p.getSize(); if(sz==2)return (long)getShort(toAddr(a))&0xffffL; if(sz==1)return (long)getByte(toAddr(a))&0xffL; return (long)getInt(toAddr(a))&0xffffffffL;}catch(Exception e){return null;}}
    }
    return null;
  }
  String hx(long v){return Long.toHexString(v&0xffffffffL).toUpperCase();}
  /* decompose pointer into base-kind + const offset: returns "A<i>+off", "S:off", or null */
  String ptrBase(Varnode p,long off,int dep){
    if(p==null||dep>20)return null;
    if(p.isConstant())return null;
    PcodeOp d=p.getDef();
    if(d==null){ HighVariable hv=p.getHigh();
      if(hv instanceof HighParam)return "A"+((HighParam)hv).getSlot()+"+"+hx(off);
      if(p.isRegister()&&p.getOffset()==SP)return "S:"+hx(off);
      return null;}
    switch(d.getOpcode()){
      case PcodeOp.COPY: case PcodeOp.CAST: case PcodeOp.INDIRECT: return ptrBase(d.getInput(0),off,dep+1);
      case PcodeOp.PTRSUB: case PcodeOp.INT_ADD:{Long b=cval(d.getInput(1),0); if(b!=null)return ptrBase(d.getInput(0),off+b,dep+1);
        Long a=cval(d.getInput(0),0); if(a!=null)return ptrBase(d.getInput(1),off+a,dep+1); return null;}
      case PcodeOp.PTRADD:{Long b=cval(d.getInput(1),0),c=cval(d.getInput(2),0); if(b!=null&&c!=null)return ptrBase(d.getInput(0),off+b*c,dep+1); return null;}
    }
    return null;
  }
  String leafAddr(Varnode addr,int sz){
    Long a=cval(addr,0);
    if(a!=null)return (a<0x180000?"K:":"R:")+hx(a)+":"+sz;
    String b=ptrBase(addr,0,0);
    if(b!=null)return b.startsWith("S:")?b:("P"+b.substring(1)+":"+sz);
    return null;
  }
  Set<String> deps(Varnode v,int dep){
    Set<String> out=new TreeSet<>();
    if(v==null||v.isConstant())return out;
    if(memo.containsKey(v))return memo.get(v);
    if(v.isAddress()&&!v.getAddress().isStackAddress()&&v.getOffset()<0x180000){out.add("K:"+hx(v.getOffset())+":"+v.getSize());return out;}
    memo.put(v,out); // cycle guard (phi loops)
    PcodeOp d=v.getDef();
    if(d==null){
      HighVariable hv=v.getHigh();
      if(hv instanceof HighParam){out.add("A"+((HighParam)hv).getSlot());return out;}
      if(v.isAddress()){long o=v.getOffset(); if(v.getAddress().isStackAddress())out.add("S:"+hx(o)); else out.add((o<0x180000?"K:":"R:")+hx(o)+":"+v.getSize());return out;}
      if(v.getAddress().isStackAddress()){out.add("S:"+hx(v.getOffset()));return out;}
      if(v.isRegister()&&v.getOffset()!=GBR&&v.getOffset()!=SP)out.add("REG:"+hx(v.getOffset()));
      return out;}
    int o=d.getOpcode();
    if(o==PcodeOp.LOAD){
      String l=leafAddr(d.getInput(1),v.getSize());
      if(l!=null){out.add(l); if(!l.startsWith("K:")&&!l.startsWith("R:"))
          for(String s:deps(d.getInput(1),dep+1)) if(!s.startsWith("A")&&!s.startsWith("S:")) out.add("I:"+s);
        return out;}
      out.add("X"); for(String s:deps(d.getInput(1),dep+1))out.add("I:"+s); return out;}
    if(o==PcodeOp.CALL||o==PcodeOp.CALLIND){out.add("C:"+d.getSeqnum().getTarget().toString());return out;}
    if(o==PcodeOp.INDIRECT){out.addAll(deps(d.getInput(0),dep+1));return out;}
    for(int i=0;i<d.getNumInputs();i++){ if(o==PcodeOp.PTRADD&&i==2)continue; out.addAll(deps(d.getInput(i),dep+1)); }
    return out;
  }
  String js(Collection<String> s){StringBuilder b=new StringBuilder("[");boolean f=true;for(String x:s){if(!f)b.append(",");f=false;b.append("\"").append(x).append("\"");}return b.append("]").toString();}
  public void run() throws Exception {
    String[] a=getScriptArgs();
    for(String l:Files.readAllLines(Paths.get(a[1]))){String[] f=l.split("\t");gbr.put(Long.parseLong(f[0],16),Long.parseLong(f[1],16));}
    di=new DecompInterface(); di.openProgram(currentProgram);
    int nf=0,nerr=0;
    try(PrintWriter out=new PrintWriter(Files.newBufferedWriter(Paths.get(a[0])))){
      FunctionIterator fit=currentProgram.getFunctionManager().getFunctions(true);
      while(fit.hasNext()){ fn=fit.next(); if(monitor.isCancelled())break; memo.clear();
        DecompileResults r=di.decompileFunction(fn,60,monitor); nf++;
        if(r==null||!r.decompileCompleted()){out.println("{\"fn\":\""+hx(fn.getEntryPoint().getOffset())+"\",\"err\":\"nodecomp\"}");nerr++;continue;}
        HighFunction h=r.getHighFunction();
        StringBuilder sb=new StringBuilder("{\"fn\":\""+hx(fn.getEntryPoint().getOffset())+"\",\"ops\":[");
        boolean first=true;
        Iterator<PcodeOpAST> it=h.getPcodeOps();
        while(it.hasNext()){PcodeOpAST op=it.next(); int o=op.getOpcode(); String at=hx(op.getSeqnum().getTarget().getOffset());
          String rec=null;
          try{
          if(o==PcodeOp.STORE){
            String dst=leafAddr(op.getInput(1),op.getInput(2).getSize()); if(dst==null)dst="?";
            Set<String> idx=new TreeSet<>(); if(dst.equals("?")||dst.startsWith("P")) for(String s:deps(op.getInput(1),0)) idx.add(s);
            rec="{\"k\":\"st\",\"at\":\""+at+"\",\"dst\":\""+dst+"\",\"v\":"+js(deps(op.getInput(2),0))+",\"ix\":"+js(idx)+"}";
          } else if(o==PcodeOp.CALL||o==PcodeOp.CALLIND){
            Long t=o==PcodeOp.CALL?Long.valueOf(op.getInput(0).getAddress().getOffset()):cval(op.getInput(0),0);
            StringBuilder ab=new StringBuilder("[");
            List<String> cargs=new ArrayList<>();
            for(int i=1;i<op.getNumInputs();i++){ if(i>1)ab.append(","); Varnode in=op.getInput(i);
              Long c=cval(in,0); String pb=ptrBase(in,0,0);
              Set<String> ds=new TreeSet<>(deps(in,0)); if(pb!=null&&pb.startsWith("S:"))ds.add("&"+pb);
              ab.append(js(ds)); cargs.add(c==null?"null":"\""+hx(c)+"\"");}
            ab.append("]");
            rec="{\"k\":\"call\",\"at\":\""+at+"\",\"t\":"+(t==null?"null":"\""+hx(t)+"\"")+",\"c\":["+String.join(",",cargs)+"],\"a\":"+ab+"}";
          } else if(o==PcodeOp.RETURN&&op.getNumInputs()>1){
            rec="{\"k\":\"ret\",\"at\":\""+at+"\",\"v\":"+js(deps(op.getInput(1),0))+"}";
          } else if(o==PcodeOp.CBRANCH){
            rec="{\"k\":\"br\",\"at\":\""+at+"\",\"v\":"+js(deps(op.getInput(1),0))+"}";
          }
          }catch(Exception ex){rec="{\"k\":\"err\",\"at\":\""+at+"\"}";}
          if(rec!=null){if(!first)sb.append(",");first=false;sb.append(rec);}
        }
        out.println(sb.append("]}"));
      }
    }
    println("functions: "+nf+" nodecomp: "+nerr);
    di.dispose();
  }
}
