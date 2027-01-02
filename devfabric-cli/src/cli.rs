use std::env;
use std::path::{Path, PathBuf};

use anyhow::{bail, Result};

use crate::commands;
use crate::config::Config;

pub fn run() -> Result<()> {
    let args: Vec<String> = env::args().collect();
    run_with_args(&args)
}

fn run_with_args(args: &[String]) -> Result<()> {
    let (cli_api_url, explicit_config, rest) = extract_global_flags(&args[1..])?;

    if rest.is_empty() {
        print_help();
        return Ok(());
    }

    match args[1].as_str() {
        "--version" | "-V" => {
            println!("devfabric-cli {}", env!("CARGO_PKG_VERSION"));
        }
        "init" => commands::init()?,
    match rest[0].as_str() {
        "--version" => {
            println!("devfabric {}", env!("CARGO_PKG_VERSION"));
            Ok(())
        }
        "-h" | "--help" | "help" => {
            print_help();
            Ok(())
        }
        "init" => {
            let mut global = false;
            let mut init_url = cli_api_url.clone();
            let mut i = 1;
            while i < rest.len() {
                match rest[i].as_str() {
                    "--global" | "-g" => global = true,
                    "--api-url" => {
                        if i + 1 >= rest.len() {
                            bail!("Option --api-url requires a value");
                        }
                        i += 1;
                        init_url = Some(rest[i].clone());
                    }
                    other => bail!("Unknown option for init: {}", other),
                }
                i += 1;
            }
            commands::init(global, init_url.as_deref())
        }
        "config" => handle_config_command(&rest[1..], cli_api_url.as_deref(), explicit_config.as_deref()),
        "ai" => {
            if rest.len() < 2 {
                bail!("Usage: devfabric ai <prompt>");
            }
            let config = Config::load(cli_api_url.as_deref(), explicit_config.as_deref())?;
            commands::ai_command(&rest[1..].join(" "), &config)
        }
        "test" => {
            let config = Config::load(cli_api_url.as_deref(), explicit_config.as_deref())?;
            commands::generate_tests(&config)
        }
        "debug" => {
            if rest.len() < 2 {
                bail!("Usage: devfabric debug <error-message>");
            }
            let config = Config::load(cli_api_url.as_deref(), explicit_config.as_deref())?;
            commands::debug_command(&rest[1..].join(" "), &config)
        }
        "deploy" => commands::deploy(),
        other => {
            eprintln!("Unknown command: {}", other);
            print_help();
            std::process::exit(1);
        }
    }

    Ok(())
}

#[allow(dead_code)]
mod config {
    use std::env;

    pub fn get_api_url() -> String {
        env::var("DEVFABRIC_API_URL").unwrap_or_else(|_| "http://localhost:8000".to_string())
    }
    pub fn get_api_key() -> Option<String> {
        env::var("DEVFABRIC_API_KEY").ok()
    }
}

fn handle_config_command(
    args: &[String],
    cli_api_url: Option<&str>,
    explicit_config: Option<&Path>,
) -> Result<()> {
    if args.is_empty() || matches!(args[0].as_str(), "-h" | "--help") {
        print_config_help();
        return Ok(());
    }

    match args[0].as_str() {
        "show" => {
            let config = Config::load(cli_api_url, explicit_config)?;
            commands::config_show(&config)
        }
        "path" => commands::config_path(),
        "set-url" => {
            let mut global = false;
            let mut url: Option<String> = None;
            for arg in &args[1..] {
                if arg == "--global" || arg == "-g" {
                    global = true;
                } else if arg.starts_with('-') {
                    bail!("Unknown option for config set-url: {}", arg);
                } else if url.is_none() {
                    url = Some(arg.clone());
                } else {
                    bail!("Unexpected argument: {}", arg);
                }
            }
            let url = url.ok_or_else(|| anyhow::anyhow!("Usage: devfabric config set-url [--global] <url>"))?;
            commands::config_set_url(&url, global)
        }
        other => bail!("Unknown config subcommand '{}'. Try 'devfabric config --help'.", other),
    }
}

fn extract_global_flags(args: &[String]) -> Result<(Option<String>, Option<PathBuf>, Vec<String>)> {
    let mut cli_api_url: Option<String> = None;
    let mut explicit_config: Option<PathBuf> = None;
    let mut rest = Vec::new();

    let mut i = 0;
    while i < args.len() {
        let arg = &args[i];
        if arg == "--api-url" && rest.is_empty() {
            if i + 1 >= args.len() {
                bail!("Option --api-url requires a value");
            }
            i += 1;
            cli_api_url = Some(args[i].clone());
        } else if let Some(val) = arg.strip_prefix("--api-url=") {
            cli_api_url = Some(val.to_string());
        } else if arg == "--config" && rest.is_empty() {
            if i + 1 >= args.len() {
                bail!("Option --config requires a value");
            }
            i += 1;
            explicit_config = Some(PathBuf::from(&args[i]));
        } else if let Some(val) = arg.strip_prefix("--config=") {
            explicit_config = Some(PathBuf::from(val));
        } else {
            rest.push(arg.clone());
        }
        i += 1;
    }
    *index += 1;
    Ok(args[*index].clone())
}

    Ok((cli_api_url, explicit_config, rest))
}

fn print_help() {
    println!("DevFabric CLI - AI Developer Experience Platform");
    println!("\nGlobal Options (put these before the command):");
    println!("  --api-url <URL>       Override DevFabric API URL for this invocation");
    println!("  --config <PATH>       Load a specific JSON configuration file");
    println!("  --version             Print the DevFabric CLI version");
    println!("\nCommands:");
    println!("  init          Initialize DevFabric in current directory");
    println!("  ai <prompt>   Send AI query about your codebase");
    println!("  test          Auto-generate test cases");
    println!("  debug <err>   Debug a specific error message");
    println!("  deploy        Deploy your project locally");
    println!("\nOptions:");
    println!("  -V, --version  Print version information");
    println!("  init [--global]       Create a DevFabric config file (no credentials stored)");
    println!("  config <subcommand>   Inspect or update endpoint preferences");
    println!("\nPlaceholder Commands (print a message only; no request, analysis or deployment yet):");
    println!("  ai <prompt>           Will send an AI query about your codebase");
    println!("  test                  Will generate test cases");
    println!("  debug <err>           Will debug a specific error message");
    println!("  deploy                Will deploy your project locally");
    println!("\nEnvironment Variables (optional):");
    println!("  DEVFABRIC_API_URL     API URL; overrides config files, --api-url overrides it");
    println!("  DEVFABRIC_API_KEY     API key; shown as set by 'config show', not used yet");
    println!("\nExamples:");
    println!("  devfabric init");
    println!("  devfabric config show");
    println!("  devfabric --api-url http://127.0.0.1:9000 config show");
    println!("  devfabric --config .devfabric.json config show");
    println!("\nPlaceholder Examples:");
    println!("  devfabric ai \"Explain how config files are loaded\"");
    println!("  devfabric test");
    println!("  devfabric debug \"IndexError: list index out of range\"");
    println!("  devfabric deploy");
    println!("\nFrom a source checkout, run 'cargo run --' in devfabric-cli/ instead of 'devfabric'.");
    println!("See 'devfabric config --help' for more config examples.");
    println!("\nProject: https://github.com/deepikagandla7456/devfabric");
    println!("Report Issues: https://github.com/deepikagandla7456/devfabric/issues");
}

#[cfg(test)]
mod tests {
    #[test]
    fn package_version_is_valid_semver() {
        let version = env!("CARGO_PKG_VERSION");
        let parts: Vec<&str> = version.split('.').collect();
        assert_eq!(
            parts.len(),
            3,
            "CARGO_PKG_VERSION should be MAJOR.MINOR.PATCH"
        );
        for part in parts {
            assert!(
                part.parse::<u64>().is_ok(),
                "version segment '{part}' should be numeric"
            );
        }
    }
fn print_config_help() {
    println!("Usage: devfabric config <subcommand>");
    println!("\nSubcommands:");
    println!("  show                  Show effective configuration and precedence source");
    println!("  set-url [--global] <url>  Persist api_url to project or user config");
    println!("  path                  Show project and user config file locations");
    println!("\nExamples:");
    println!("  devfabric config show");
    println!("  devfabric config set-url http://127.0.0.1:8000");
    println!("  devfabric config set-url --global http://127.0.0.1:8000");
    println!("  devfabric config path");
}
