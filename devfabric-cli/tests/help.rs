//! Runs the examples printed by the help output, so they cannot drift from the CLI.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

/// A temporary working directory, removed when the test ends.
struct Workspace(PathBuf);

impl Workspace {
    fn new(name: &str) -> Self {
        let dir = std::env::temp_dir().join(format!("devfabric_{}_{}", name, std::process::id()));
        fs::create_dir_all(&dir).expect("create temporary directory");
        Self(dir)
    }

    /// Run the CLI here, ignoring the developer's own configuration.
    fn run<S: AsRef<str>>(&self, args: &[S]) -> Output {
        self.command(args).output().expect("run devfabric")
    }

    fn command<S: AsRef<str>>(&self, args: &[S]) -> Command {
        let mut command = Command::new(env!("CARGO_BIN_EXE_devfabric"));
        command
            .args(args.iter().map(AsRef::as_ref))
            .current_dir(&self.0)
            .env("XDG_CONFIG_HOME", self.user_config())
            .env_remove("DEVFABRIC_API_URL")
            .env_remove("DEVFABRIC_API_KEY");
        command
    }

    fn user_config(&self) -> PathBuf {
        self.0.join("user-config")
    }

    fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for Workspace {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn stdout(output: &Output) -> String {
    String::from_utf8(output.stdout.clone()).expect("output is UTF-8")
}

/// Arguments of every `  devfabric ...` line under the given heading.
fn examples(help: &str, heading: &str) -> Vec<Vec<String>> {
    help.lines()
        .skip_while(|line| *line != heading)
        .skip(1)
        .map_while(|line| line.strip_prefix("  devfabric "))
        .map(split_args)
        .collect()
}

/// Split on spaces, keeping double-quoted text together as a shell would.
fn split_args(line: &str) -> Vec<String> {
    line.split('"')
        .enumerate()
        .flat_map(|(i, part)| {
            if i % 2 == 1 {
                vec![part.to_string()]
            } else {
                part.split_whitespace().map(str::to_string).collect()
            }
        })
        .collect()
}

#[test]
fn every_help_example_runs_in_the_order_shown() {
    let workspace = Workspace::new("help_examples");
    let help = stdout(&workspace.run(&["--help"]));
    let config_help = stdout(&workspace.run(&["config", "--help"]));

    let working = examples(&help, "Examples:");
    let placeholders = examples(&help, "Placeholder Examples:");
    let config = examples(&config_help, "Examples:");
    assert_eq!((working.len(), placeholders.len(), config.len()), (4, 4, 4));

    for args in working.iter().chain(&placeholders).chain(&config) {
        let output = workspace.run(args);
        assert!(
            output.status.success(),
            "example {:?} failed: {}",
            args,
            String::from_utf8_lossy(&output.stderr)
        );
    }

    assert!(workspace.path().join(".devfabric.json").exists());
    assert!(workspace
        .user_config()
        .join("devfabric/config.json")
        .exists());
}

#[test]
fn placeholder_examples_cover_exactly_the_placeholder_commands() {
    let workspace = Workspace::new("help_placeholders");
    let help = stdout(&workspace.run(&["--help"]));

    let listed: Vec<&str> = help
        .lines()
        .skip_while(|line| !line.starts_with("Placeholder Commands"))
        .skip(1)
        .take_while(|line| !line.is_empty())
        .filter_map(|line| line.split_whitespace().next())
        .collect();
    let shown: Vec<String> = examples(&help, "Placeholder Examples:")
        .into_iter()
        .map(|args| args[0].clone())
        .collect();

    assert_eq!(listed, ["ai", "test", "debug", "deploy"]);
    assert_eq!(shown, listed);
}

#[test]
fn documented_environment_variables_behave_as_described() {
    let workspace = Workspace::new("help_environment");
    assert!(workspace.run(&["init"]).status.success());
    let show = |args: &[&str]| {
        let output = workspace
            .command(args)
            .env("DEVFABRIC_API_URL", "http://env.example:8000")
            .env("DEVFABRIC_API_KEY", "secret-key")
            .output()
            .expect("run devfabric");
        assert!(output.status.success());
        stdout(&output)
    };

    let from_env = show(&["config", "show"]);
    assert!(from_env.contains("http://env.example:8000 (environment"));
    assert!(from_env.contains("[SET via DEVFABRIC_API_KEY]"));
    assert!(!from_env.contains("secret-key"));

    let from_flag = show(&["--api-url", "http://flag.example:9000", "config", "show"]);
    assert!(from_flag.contains("http://flag.example:9000 (CLI flag"));
}

#[test]
fn help_links_point_to_the_maintained_repository() {
    let workspace = Workspace::new("repository_links");
    let output = workspace.run(&["--help"]);
    assert!(output.status.success());

    let help = stdout(&output);
    assert!(help.contains("Project: https://github.com/deepikagandla7456/devfabric"));
    assert!(help.contains("Report Issues: https://github.com/deepikagandla7456/devfabric/issues"));
    assert!(!help.contains("https://devfabric.ai/beta"));
    assert!(!help.contains("https://github.com/devfabric/issues"));
}
