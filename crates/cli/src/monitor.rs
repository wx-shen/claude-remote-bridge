//! Private, read-only line protocol. The application owns stdin and its lifetime.
use super::*;
use std::process::{Child, ChildStdin, ChildStdout};

struct Worker {
    child: Child,
    input: ChildStdin,
    output: BufReader<ChildStdout>,
}

impl Worker {
    fn start(root: &Path) -> io::Result<Self> {
        let mut child = python(&root.join("runtime/monitor.py"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()?;
        Ok(Self {
            input: child.stdin.take().unwrap(),
            output: BufReader::new(child.stdout.take().unwrap()),
            child,
        })
    }
    fn request(&mut self, op: &str) -> io::Result<Value> {
        writeln!(self.input, "{op}")?;
        self.input.flush()?;
        let mut response = String::new();
        if self.output.read_line(&mut response)? == 0 {
            return Err(io::Error::other("状态采集进程已退出"));
        }
        Ok(serde_json::from_str(&response)?)
    }
}
impl Drop for Worker {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn valid(op: &str) -> bool {
    matches!(op, "status" | "sessions" | "events")
}

pub fn run(root: &Path) -> io::Result<()> {
    let mut worker = None;
    let mut out = io::stdout().lock();
    for line in io::stdin().lock().lines() {
        let op = line?;
        let mut response = json!({"ok":false});
        if valid(&op) {
            // Only immutable queries may be retried when the child pipe breaks.
            for _ in 0..2 {
                if worker.is_none() {
                    worker = Some(Worker::start(root)?);
                }
                match worker.as_mut().unwrap().request(&op) {
                    Ok(r) => {
                        response = r;
                        break;
                    }
                    Err(_) => worker = None,
                }
            }
        }
        writeln!(out, "{response}")?;
        out.flush()?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn accepts_only_read_operations() {
        for op in ["status", "sessions", "events"] {
            assert!(valid(op));
        }
        for op in [
            "",
            "manage",
            "reload",
            "reconnect",
            "status --json",
            "status\nrepair",
        ] {
            assert!(!valid(op));
        }
    }
}
