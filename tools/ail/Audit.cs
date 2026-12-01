using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Collections.Generic;
using ScriptTool;
Encoding.RegisterProvider(CodePagesEncodingProvider.Instance);
Directory.CreateDirectory(args[1]);
using var log = new StreamWriter(Path.Combine(args[1],"parsing.tsv"),false,new UTF8Encoding(false));
log.WriteLine("block\tversion\tresult");
foreach(var file in Directory.GetFiles(args[0],"*.bin").Order()) {
    var name=Path.GetFileNameWithoutExtension(file);
    var errors=new List<string>();
    foreach(var version in new[]{0,1,2}){
        try{
            var script=new Script();
            script.Load(file,Encoding.GetEncoding(932),version);
            script.ExportDisasm(Path.Combine(args[1],name+".txt"));
            log.WriteLine($"{name}\t{version}\tok"); break;
        } catch(Exception ex){
            errors.Add(ex.Message);
            if(version==2)log.WriteLine($"{name}\t\t{string.Join(" / ",errors)}");
        }
    }
}
