"""
Mobile on/off switch for the ColdReach EC2 server (AWS Lambda, Python 3.13).

Called two ways:
    - From the phone through the Lambda Function URL:
        GET     /       -> the control page (page.html)
        POST    /api    -> JSON {"action": "status" | "start" | "stop"},
                           needs the header X-Control-Password
    -By EventBridge Scheduler every night at 9 PM IST, with the event
    {"source": "scheduler", "action": "stop"}. Only AWS principals allowed
    to invoke this function can call it that way, so no password is needed.

Secrets are SecureString parameters in SSM Parameter Store, read on every
request: Changing the password there locks out a lost phone at once.
Role permissions: deploy/iam-control-lambda-policy.json
"""

import base64
import hmac
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

import boto3

# ------------------------------------------------------------
# Settings (none of these are secrets)
# ------------------------------------------------------------
REGION = "ap-south-1"
INSTANCE_ID = "i-00cb1f1ffe7b4eeec"
DOMAIN = "saurabhamrutkar.com"
UPTIME_MONITOR_ID = "804808359"
# Same script server.ps1 runs over SSH, run here through SSM as ubuntu
BACKUP_CMD = "sudo -u ubuntu -H /home/ubuntu/coldreach-backup.sh"
PASSWORD_PARAM = "/coldreach/control/password"
UPTIME_KEY_PARAM = "/coldreach/control/uptimerobot-key"

# Created once per Lambda container and reused by later requests
ec2 = boto3.client("ec2", region_name=REGION)
ssm = boto3.client("ssm", region_name=REGION)


# ------------------------------------------------------------
# Helpers
# ------------------------------------------------------------

def get_secret(name):
    """Decrypted value of a SecureString parameter."""
    return ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]


def get_server():
    """State ("running", "stopped", "pending", ...) and public IP."""
    reservations = ec2.describe_instances(InstanceIds=[INSTANCE_ID])["Reservations"]
    instance = reservations[0]["Instances"][0]
    return instance["State"]["Name"], instance.get("PublicIpAddress")


def site_is_healthy():
    """True if https://DOMAIN/api/health answers 200 within 5 seconds."""
    try:
        with urllib.request.urlopen(f"https://{DOMAIN}/api/health", timeout=5) as r:
            return r.status == 200
    except Exception:
        return False


def set_uptime_monitor(status):
    """Pause (0) or resume (1) the UptimeRobot monitor.
    Only logs a warning on failure: the server matters more."""
    try:
        body = urllib.parse.urlencode({
            "api_key": get_secret(UPTIME_KEY_PARAM),
            "id": UPTIME_MONITOR_ID,
            "status": status,
            "format": "json",
        }).encode()
        request = urllib.request.Request(
            "https://api.uptimerobot.com/v2/editMonitor", data=body,
            headers={"User-Agent": "coldreach-control"})
        with urllib.request.urlopen(request,timeout=10) as r:
            result = json.load(r)
        if result.get("stat") != "ok":
            raise RuntimeError(result.get("error"))
        print("Uptime monitor", "resumed" if status == 1 else "paused")
    except Exception as e:
        print("WARNING: could not change the uptime monitor:", e)


# ------------------------------------------------------------
# Actions
# ------------------------------------------------------------

def do_status():
    state, ip = get_server()
    healthy = state == "running" and site_is_healthy()
    if healthy:
        # Turns monitoring back on after a start. Safe to repeat.
        set_uptime_monitor(1)
    return {"state": state, "ip": ip, "healthy": healthy}


def do_start():
    state, _ = get_server()
    if state != "stopped":
        return {"message": f"Server is already {state}."}
    ec2.start_instances(InstanceIds=[INSTANCE_ID])
    return {"message": "Starting. The site needs about 3 minutes."}


def run_backup():
    """Run the backup script on the server through SSM. True if it worked."""
    command_id = ssm.send_command(
        InstanceIds=[INSTANCE_ID],
        DocumentName = "AWS-RunShellScript",
        Comment="Backup before stop (control page)",
        Parameters= {"commands": [BACKUP_CMD]},
    )["Command"]["CommandId"]

    for _ in range(40):     # wait up to about 2 minutes
        time.sleep(3)
        try:
            result = ssm.get_command_invocation(CommandId=command_id, InstanceId=INSTANCE_ID)
        except ssm.exceptions.InvocationDoesNotExist:
            continue # SSM has not registered the command yet
        if result["Status"] not in ("Pending", "InProgress", "Delayed"):
            print("Backup:", result["Status"], result["StandardOutputContent"].strip(),
                  result["StandardErrorContent"].strip())
            return result["Status"] == "Success"
    print("Backup: no result in 2 minutes")
    return False


def do_stop(force=False):
    """Back up, pause the monitor, stop. Without force, a failed backup
    keeps the server running (like server.ps1 stop)."""
    state, _= get_server()
    if state != "running":
        return {"message": f"Server is already {state}."}

    backed_up = run_backup()
    if not backed_up and not force:
        return {"error": "Backup failed, so the server was NOT stopped."}

    # Planned stop: pause the monitor first, so it does not email "site down"
    set_uptime_monitor(0)
    ec2.stop_instances(InstanceIds=[INSTANCE_ID])
    if backed_up:
        return {"message": "Backup done. Stopping the server."}
    return { "message": "Backup FAILED, server stopped anyway (nightly stop)."}


ACTIONS = {"status": do_status, "start": do_start, "stop": do_stop}


# ------------------------------------------------------------
# Entry point
# ------------------------------------------------------------

def respond(status_code, body, content_type="application/json"):
    if content_type == "application/json":
        body = json.dumps(body)
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": content_type, "Cache-Control": "no-store"},
        "body": body,
    }


def lambda_handler(event, context):
    # 1. Nightly schedule: a direct invoke, not a web request
    if "requestContext" not in event:
        if event.get("source") == "scheduler" and event.get("action") == "stop":
            result = do_stop(force=True) # a forgotten server must not run all night
            print(result)
            return result
        return { "error" : "Unknown event" }

    method = event["requestContext"]["http"]["method"]
    path = event.get("rawPath", "/")

    # 2. The page itself (it holds no secrets)
    if method == "GET" and path == "/":
        page = (Path(__file__).parent / "page.html").read_text(encoding="utf-8")
        return respond(200, page, "text/html; charset=utf-8")

    # 3. The API: check the password before anything else
    if method == "POST" and path == "/api":
        sent = (event.get("headers") or {}).get("x-control-password", "")
        if not hmac.compare_digest(sent.encode(), get_secret(PASSWORD_PARAM).encode()):
            time.sleep(1) # slows down the guessing
            return respond(401, {"error": "Wrong password"})

        body = event.get("body") or "{}"
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body).decode()
        try:
            action = json.loads(body).get("action")
        except ValueError:
            action = None
        if action not in ACTIONS:
            return respond(400, {"error": "Unknown action"})

        try:
            return respond(200, ACTIONS[action]())
        except Exception as e:
            print("ERROR:", repr(e))
            return respond(500, {"error": f"{type(e).__name__}: {e}"})

    return respond(404, { "error": "Not Found"})
