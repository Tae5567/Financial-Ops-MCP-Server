# Manage API keys 
import argparse

from finops import auth


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("user_id")
    c.add_argument("role", choices=sorted(auth.ROLE_PERMISSIONS))
    c.add_argument("--merchants", help="Comma-separated merchant IDs to restrict this key to")
    r = sub.add_parser("revoke")
    r.add_argument("user_id")
    sub.add_parser("list")
    args = p.parse_args()

    if args.cmd == "create":
        scope = args.merchants.split(",") if args.merchants else None
        key = auth.create_key(args.user_id, args.role, scope)
        print(f"Created key for {args.user_id} ({args.role}, merchants: {scope or 'all'})")
        print(f"\n  {key}\n")
        print("Copy it now. It is stored only as a hash and cannot be shown again.")
    elif args.cmd == "revoke":
        print(f"Revoked {auth.revoke_user(args.user_id)} key(s) for {args.user_id}")
    else:
        for h, rec in auth._load().items():
            state = "active " if rec["active"] else "REVOKED"
            print(f"  {state} {rec['user_id']:<10} {rec['role']:<12} "
                  f"merchants={rec['merchant_scope'] or 'all'}  hash={h[:12]}...")


if __name__ == "__main__":
    main()