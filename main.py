"""CLI entrypoint for CS Opportunity Radar."""

from __future__ import annotations

import argparse
import json
import threading
import webbrowser
from pathlib import Path

from radar.config import Settings, today_istanbul_iso
from radar.ics_generator import generate_ics_for_opportunities
from radar.pipeline import OpportunityPipeline
from radar.server import create_server, enrich_opportunity
from radar.storage import SQLiteOpportunityStore


def export_static_bundle(store: SQLiteOpportunityStore, out_dir: str | Path = "web/data") -> int:
    """Export a sanitized static JSON + ICS snapshot for GitHub Pages (zero personal notes/keys)."""
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    raw_items = [
        item for item in store.list_active_opportunities() if not item.get("is_demo")
    ]
    sanitized: list[dict] = []
    by_category: dict[str, int] = {}
    verified_links = 0

    for item in raw_items:
        clean = enrich_opportunity(item)
        clean["user_status"] = "none"
        clean["user_note"] = ""
        sanitized.append(clean)

        cat = clean["category"]
        by_category[cat] = by_category.get(cat, 0) + 1
        if clean.get("link_status") in ("verified", "protected"):
            verified_links += 1

    (target_dir / "opportunities.json").write_text(
        json.dumps({"items": sanitized}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (target_dir / "stats.json").write_text(
        json.dumps(
            {
                "active_count": len(sanitized),
                "verified_links_count": verified_links,
                "saved_count": 0,
                "applied_count": 0,
                "hidden_count": 0,
                "by_category": by_category,
                "today_istanbul": today_istanbul_iso(),
                "static_mode": True,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (target_dir / "calendar.ics").write_text(
        generate_ics_for_opportunities(sanitized),
        encoding="utf-8",
    )
    return len(sanitized)


def _print_report(report_dict: dict) -> None:
    print("\n=== CS Fırsat Radarı Tarama Raporu ===")
    print(f"Mod                  : {report_dict['mode']}")
    print(f"Tarih (TR / TSİ)     : {report_dict['today_istanbul']}")
    print(f"Temizlenen Demo Kaydı: {report_dict.get('purged_demo', 0)}")
    print(f"Keşfedilen Aday Link : {report_dict['discovered']}")
    print(f"Önbellekten Atlanan  : {report_dict['skipped_seen']}")
    print(f"Ayrıştırılan Etkinlik: {report_dict['extracted']}")
    print(f"Reddedilen (Gürültü) : {report_dict['rejected_pages']}")
    print(f"404 / Ölü Link Elenen: {report_dict.get('dead_links_filtered', 0)}")
    print(f"Süresi Geçmiş Elenen : {report_dict['expired_filtered']}")
    print(f"Birleştirilen Tekrar : {report_dict['duplicates_merged']}")
    print(f"Yeni Eklenen Fırsat  : {report_dict['inserted']}")
    print(f"Arşivlenen Eski Kayıt: {report_dict['archived_existing']}")
    print(f"Telegram Bildirimi   : {report_dict['notifications_sent']}")
    if report_dict["inserted_titles"]:
        print("\nYeni Eklenenler:")
        for title in report_dict["inserted_titles"]:
            print(f"  - {title}")
    print("")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cs-opportunity-radar",
        description="Bilgisayar Mühendisliği hackathon, yarışma ve eğitim takip sistemi.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_demo = sub.add_parser("demo", help="Çevrimdışı demo veri seti ile pipeline testi çalıştır.")
    p_demo.add_argument("--json", action="store_true", help="Raporu JSON olarak yazdır.")

    p_scan = sub.add_parser("scan", help="Canlı kaynaklardan HTTP 404 korumalı tarama yap.")
    p_scan.add_argument("--include-demo", action="store_true", help="Canlıya ek demo kaynakları da ekle.")
    p_scan.add_argument("--no-notify", action="store_true", help="Telegram bildirimi gönderme.")
    p_scan.add_argument("--json", action="store_true", help="Raporu JSON olarak yazdır.")

    p_verify = sub.add_parser("verify-links", help="Kayıtlı tüm aktif fırsatların linklerini yeniden doğrula.")
    p_verify.add_argument("--json", action="store_true", help="Sonucu JSON olarak yazdır.")

    p_serve = sub.add_parser("serve", help="Yerel web arayüzünü ve API sunucusunu başlat.")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument(
        "--open",
        action="store_true",
        help="Sunucu dinlemeye başladığında varsayılan tarayıcıyı otomatik aç.",
    )
    p_serve.add_argument(
        "--no-autoscan",
        action="store_true",
        help="Veritabanı boşsa açılışta otomatik canlı tarama yapma.",
    )

    p_ics = sub.add_parser("export-ics", help="Aktif fırsatları .ics takvim dosyası olarak dışa aktar.")
    p_ics.add_argument("--output", default="data/cs-firsat-radari.ics")

    p_static = sub.add_parser("export-static", help="GitHub Pages için temiz JSON + ICS çıktısı üret.")
    p_static.add_argument("--out-dir", default="web/data")

    args = parser.parse_args(argv)
    settings = Settings.from_env()
    store = SQLiteOpportunityStore(settings.db_path)

    if args.command == "demo":
        report = OpportunityPipeline(settings=settings, store=store).run(
            demo=True, send_notifications=False
        )
        if args.json:
            print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        else:
            _print_report(report.to_dict())
        return 0

    if args.command == "scan":
        report = OpportunityPipeline(settings=settings, store=store).run(
            demo=False,
            include_demo=args.include_demo,
            send_notifications=not args.no_notify,
        )
        if args.json:
            print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        else:
            _print_report(report.to_dict())
        return 0

    if args.command == "verify-links":
        summary = OpportunityPipeline(settings=settings, store=store).verify_stored_links()
        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            print(
                f"Link kontrolü tamamlandı: {summary['checked']} kontrol edildi, "
                f"{summary['verified']} aktif (200), {summary['protected']} WAF korumalı, "
                f"{summary['archived_dead']} ölü/404 link arşivlendi."
            )
        return 0

    if args.command == "export-ics":
        items = store.list_active_opportunities()
        ics_content = generate_ics_for_opportunities(items)
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(ics_content, encoding="utf-8")
        print(f"{len(items)} fırsat '{out_path}' dosyasına aktarıldı.")
        return 0

    if args.command == "export-static":
        count = export_static_bundle(store, out_dir=args.out_dir)
        print(f"{count} fırsat GitHub Pages için '{args.out_dir}' klasörüne aktarıldı.")
        return 0

    if args.command == "serve":
        purged = store.purge_demo_opportunities()
        if purged:
            print(f"{purged} adet eski demo/test kaydı temizlendi.")

        if not args.no_autoscan and store.get_stats()["active_count"] == 0:
            print("Veritabanı boş; gerçek canlı kaynaklar HTTP doğrulamasıyla taranıyor...")
            report = OpportunityPipeline(settings=settings, store=store).run(
                demo=False, send_notifications=False
            )
            print(
                f"İlk canlı tarama tamamlandı: {report.inserted} doğrulanmış fırsat eklendi "
                f"({report.dead_links_filtered} kırık/404 link elendi)."
            )

        server = create_server(host=args.host, port=args.port, settings=settings, store=store)
        url = f"http://{args.host}:{args.port}"
        print(f"CS Fırsat Radarı yayında: {url}")
        print("Durdurmak için Ctrl+C tuşlayın.")
        if args.open:
            threading.Timer(0.8, lambda: webbrowser.open(url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nSunucu kapatılıyor...")
        finally:
            server.server_close()
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
