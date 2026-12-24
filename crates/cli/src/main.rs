mod monitor;
use serde_json::{json, Value};
use std::env;
use std::io::{self, BufRead, BufReader, Write};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

fn python(path: &Path) -> Command {
    let mut cmd = Command::new("/usr/bin/python3");
    cmd.arg("-I").arg("-B").arg(path);
    cmd
}

fn error(code: i32, message: &str) -> Value {
    json!({"error":{"code":code,"message":message}})
}

fn serve(root: &Path) -> io::Result<()> {
    let cwd = env::current_dir()?;
    if !cwd.join(".git").exists()
        || cwd == Path::new("/")
        || env::var_os("HOME").map(PathBuf::from).as_ref() == Some(&cwd)
    {
        return Err(io::Error::other("请从独立 Git 工作树根目录启动"));
    }
    let mut worker = python(&root.join("gateway.py"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()?;
    let mut input = worker.stdin.take().unwrap();
    let mut output = BufReader::new(worker.stdout.take().unwrap());
    let mut stdout = io::stdout().lock();
    let mut initialized = false;
    for line in io::stdin().lock().lines() {
        let line = line?;
        let parsed = serde_json::from_str::<Value>(&line);
        let bad = parsed.is_err();
        let req = parsed.unwrap_or(Value::Null);
        let id = &req["id"];
        let method = req["method"].as_str().unwrap_or("");
        let mut reply = if bad {
            error(-32700, "Parse error")
        } else if req["jsonrpc"] != "2.0"
            || method.is_empty()
            || !(id.is_null() || id.is_string() || id.is_i64() || id.is_u64())
        {
            error(-32600, "Invalid request")
        } else if id.is_null() {
            continue;
        } else {
            match method {
                "initialize" => {
                    let version = req["params"]["protocolVersion"]
                        .as_str()
                        .filter(|v| {
                            matches!(
                                *v,
                                "2024-11-05" | "2025-03-26" | "2025-06-18" | "2025-11-25"
                            )
                        })
                        .unwrap_or("2025-11-25");
                    initialized = true;
                    json!({"result":{"serverInfo":{"name":"claude-remote-bridge","version":env!("CARGO_PKG_VERSION")},"protocolVersion":version,"capabilities":{"tools":{}},"instructions":"仅限当前工作树。仅按用户授权派发，结果未知时不要重发。"}})
                }
                "ping" => json!({"result":{}}),
                _ if !initialized => error(-32002, "Not initialized"),
                "tools/call"
                    if !req["params"]["name"].is_string()
                        || req["params"]
                            .get("arguments")
                            .is_some_and(|a| !a.is_object()) =>
                {
                    error(-32602, "Invalid tool parameters")
                }
                "tools/list" | "tools/call" => {
                    writeln!(input, "{line}")?;
                    input.flush()?;
                    let mut response = String::new();
                    if output.read_line(&mut response)? == 0 {
                        return Err(io::Error::other("插件进程已退出"));
                    }
                    let result: Value = serde_json::from_str(&response)?;
                    json!({"result":result})
                }
                _ => error(-32601, "Method not found"),
            }
        };
        reply["jsonrpc"] = json!("2.0");
        reply["id"] = id.clone();
        writeln!(stdout, "{reply}")?;
        stdout.flush()?;
    }
    drop(input);
    if !worker.wait()?.success() {
        return Err(io::Error::other("插件进程异常退出"));
    }
    Ok(())
}

fn main() -> io::Result<()> {
    let exe = env::current_exe()?.canonicalize()?;
    let bundled = exe
        .parent()
        .and_then(Path::parent)
        .map(|p| p.join("Resources/core"));
    let root = bundled
        .as_deref()
        .into_iter()
        .chain(exe.ancestors())
        .find(|p| p.join("gateway.py").is_file() && p.join("Cargo.toml").is_file())
        .ok_or_else(|| io::Error::other("未找到安装目录"))?;
    let mut args = env::args_os();
    let name = PathBuf::from(args.next().unwrap());
    let mut rest: Vec<_> = args.collect();
    let alias = matches!(
        name.file_name().and_then(|x| x.to_str()),
        Some("claude" | "claude-gcp")
    );
    if !alias && rest.len() == 2 && rest[0] == "sync" && rest[1] == "status" {
        rest = vec!["claude-gcp".into(), "--sync-status".into()];
    }
    if alias || rest.first().is_some_and(|x| x == "claude-gcp") {
        if !alias {
            rest.remove(0);
        }
        let check = rest.len() == 1 && rest[0] == "--check";
        let file = if check { "legacy-sshfs" } else { "bridge" };
        return Err(python(&root.join("plugins/claude-gcp").join(file))
            .args(rest)
            .exec());
    }
    match rest.first().and_then(|x| x.to_str()) {
        None | Some("serve") => serve(root),
        Some("status") if rest.len() == 2 && rest[1] == "--json" => {
            Err(python(&root.join("gateway.py")).args(rest).exec())
        }
        Some("monitor") if rest.len() == 1 => monitor::run(root),
        Some("manage") if rest.len() == 1 => Err(python(&root.join("runtime/manage.py")).exec()),
        Some("plugins" | "doctor") => Err(python(&root.join("gateway.py")).args(rest).exec()),
        Some("--version") => {
            println!("claude-remote-bridge {}", env!("CARGO_PKG_VERSION"));
            Ok(())
        }
        Some("--help" | "-h") => {
            println!("claude-remote-bridge (crb) [serve | plugins | doctor | status --json | sync status | claude-gcp ...]");
            Ok(())
        }
        _ => Err(io::Error::other("未知命令，请用 --help 查看")),
    }
}
