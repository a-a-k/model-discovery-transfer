"""Rebuild only the two entry points using the exact release's libraries."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import zipfile

if os.environ.get("GITHUB_ACTIONS")!="true":
    raise SystemExit("GitHub Actions only")


def output(*cmd):
    return subprocess.check_output(cmd,text=True).strip()


def run(*cmd):
    subprocess.run(cmd,check=True)


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


root=Path(".run/train-ticket")
out=Path(".run/booking")
out.mkdir(parents=True)
data={}
for service in ("security","preserve"):
    name=f"ts-{service}-service"
    file=f"{name}/src/main/java/{service}/{service.capitalize()}Application.java"
    src=root/file
    image={"ts-security-service":"codewisdom/ts-security-service@sha256:95e36b8c03b1e83af56be23f1e6c6eaa9ab4d2c8a524b4f00fe2ba1d0226a436",
           "ts-preserve-service":"codewisdom/ts-preserve-service@sha256:38fb31c5484371a258f6b20f8f623ee4781d1289067a082d1cd5ca88699ef438"}[name]
    run("docker","pull",image)
    lock=output("docker","image","inspect","--format","{{index .RepoDigests 0}}",image)
    jar=out/(name+"-1.0.jar")
    container=output("docker","create",image)
    run("docker","cp",container+":/app/"+jar.name,str(jar))
    work=Path(".run/classes")/service
    work.mkdir(parents=True)
    with zipfile.ZipFile(jar) as bundle:
        for f in bundle.namelist():
            if f.startswith("BOOT-INF/lib/") and f.endswith(".jar"):
                bundle.extract(f,work)
        original="BOOT-INF/classes/"+service+"/"+src.stem+".class"
        if original not in bundle.namelist():
            raise ValueError("No released application entry "+original)
        (work/src.with_suffix(".class").name).write_bytes(bundle.read(original))
    before=output("javap","-c",str(work/src.with_suffix(".class").name))
    if "RestTemplateBuilder.build:" not in before or "setConnectTimeout" in before:
        raise ValueError("Unexpected client construction in original binary")
    data[name]=dict(image=lock,jar=jar.name,base=digest(jar),source=file,before=digest(src),
                    http_libraries=[p.name for p in (work/"BOOT-INF/lib").glob("*http*")])
run("git","-C",str(root),"apply","--check",str(Path("repair/bound-connect.patch").resolve()))
factor=os.environ.get("BOOKING_FACTOR")=="yes"
if factor:
    from study.booking_factor import limits
    selected=json.loads(Path("publication/budget.json").read_bytes())
    deadlines=limits(os.environ["BOOKING_ARM"],selected["short_ms"])
for arm in ([os.environ["BOOKING_ARM"]] if factor else ("stock","bounded")):
    if arm=="bounded" or factor:
        run("git","-C",str(root),"apply",str(Path("repair/bound-connect.patch").resolve()))
    (out/arm).mkdir()
    for name,record in data.items():
        service=name.split("-")[1]
        work=Path(".run/classes")/service
        src=root/record["source"]
        text=src.read_text()
        if factor:
            timeout=deadlines[name]
            record["connect_ms"]=timeout
            if text.count("Duration.ofSeconds(2)")!=1:
                raise ValueError("Unexpected patch")
            text=text.replace("Duration.ofSeconds(2)",f"Duration.ofMillis({timeout})")
            extra="""
    @org.springframework.context.event.EventListener
    public void studyObserver(org.springframework.boot.context.event.ApplicationReadyEvent event) {
        org.springframework.web.client.RestTemplate client=event.getApplicationContext()
            .getBean("restTemplate",org.springframework.web.client.RestTemplate.class);
        studyprobe.BookingProbe.observeTarget(client,TIMEOUT);
    }
"""
            text=text[:text.rindex("}")]+extra.replace("TIMEOUT",str(timeout))+"}"
        start=text.index("return builder")
        end=text.index(";",start)
        text=text[:start]+"return studyprobe.BookingProbe.attach("+text[start+7:end]+")"+text[end:]
        temp=work/src.name
        temp.write_text(text)
        classes=work/arm
        classes.mkdir()
        run("javac","--release","8","-proc:none","-cp",str(work/"BOOT-INF/lib/*"),"-d",str(classes),
            "repair/BookingProbe.java",str(temp))
        binary=output("javap","-c",str(classes/service/(src.stem+".class")))
        if ("setConnectTimeout" in binary)!=(arm=="bounded" or factor) or "BookingProbe.attach" not in binary:
            raise RuntimeError("Client build mismatch")
        if factor and ("Duration.ofMillis:" not in binary or f"long {timeout}l" not in binary or "studyObserver" not in binary):
            raise RuntimeError("Timeout bytecode check failed")
        jar=out/record["jar"]
        target=out/arm/jar.name
        replacements={"BOOT-INF/classes/"+p.relative_to(classes).as_posix():p.read_bytes()
                      for p in classes.rglob("*.class")}
        with zipfile.ZipFile(jar) as source,zipfile.ZipFile(target,"w") as dest:
            for item in source.infolist():
                if item.filename not in replacements:
                    dest.writestr(item,source.read(item))
            for k,v in replacements.items():
                dest.writestr(k,v)
        with zipfile.ZipFile(target) as z:
            if z.testzip():
                raise RuntimeError("Corrupt archive")
        record[arm]=digest(target)
    if arm=="bounded" or factor:
        run("git","-C",str(root),"apply","-R",str(Path("repair/bound-connect.patch").resolve()))
for name,d in data.items():
    (out/d["jar"]).unlink()
(out/"build.json").write_text(json.dumps(data,indent=2))
print(json.dumps(data,indent=2))
