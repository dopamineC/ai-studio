import subprocess
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

shots_dir = Path(__file__).resolve().parent / "_shots"
shots_dir.mkdir(parents=True, exist_ok=True)


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})

        ready = False
        for _ in range(30):
            try:
                resp = page.goto("http://localhost:3000/office", wait_until="domcontentloaded", timeout=5000)
                if resp and resp.status == 200:
                    ready = True
                    break
            except Exception:
                time.sleep(0.5)
        assert ready, "Claw3D did not respond on http://localhost:3000/office"

        page.wait_for_timeout(1500)

        # Chon Demo backend + ws://localhost:18789 + token trong + bam Connect (neu man hinh ket noi dang mo)
        demo_btn = page.get_by_role("button", name="Demo backend")
        if demo_btn.count() > 0 and demo_btn.first.is_visible():
            demo_btn.first.click()
            page.wait_for_timeout(400)
            pre_txt = page.inner_text("body")
            if "Selected backend:" in pre_txt:
                assert "Selected backend: demo" in pre_txt, f"Expected Selected backend: demo, got: {pre_txt[:400]}"

            pw_inputs = page.locator('input[type="password"]')
            for idx in range(pw_inputs.count()):
                pw_inputs.nth(idx).fill("")

            conn_btn = page.get_by_role("button", name="Connect")
            if conn_btn.count() > 0 and conn_btn.first.is_visible():
                conn_btn.first.click()

        # Doi toi da 30s cho trang thai CONNECTED va du 4 nhan vat
        connected = False
        has_4_agents = False
        last_body = ""
        for sec in range(30):
            page.wait_for_timeout(1000)
            last_body = page.inner_text("body")
            low = last_body.lower()
            if "1011" in last_body or "gateway closed" in low:
                raise AssertionError(f"Gateway closed error in UI: {last_body[:500]}")
            is_conn = ("demo • connected" in low) or ("connected" in low and "disconnected" not in low)
            has_4 = ("roster 4" in low) or ("4\nagents" in low) or ("4 agents" in low)
            if is_conn and has_4:
                connected = True
                has_4_agents = True
                print(f"Connected with 4 agents after {sec + 1}s!")
                break

        assert connected and has_4_agents, f"Did not reach CONNECTED with 4 agents. Body:\n{last_body[:1000]}"

        # Dong wizard chao mung neu co de nhin ro van phong 3D
        for btn_name in ("Skip", "Close", "Dismiss", "Got it", "Open HQ"):
            try:
                b = page.get_by_role("button", name=btn_name)
                if b.count() > 0 and b.first.is_visible():
                    b.first.click()
                    page.wait_for_timeout(300)
            except Exception:
                pass

        assert page.locator("canvas").count() >= 1, "Expected 3D canvas on /office"

        s1 = shots_dir / "01_custom_start.png"
        page.screenshot(path=str(s1), full_page=False)
        print("Shot 1 (start):", s1, s1.stat().st_size, "bytes")

        # Cho trang thai working xuat hien trong replay
        saw_working = False
        for _ in range(18):
            page.wait_for_timeout(1000)
            txt = page.inner_text("body").lower()
            if "1 working" in txt or "2 working" in txt or "error" in txt and "0 error" not in txt:
                saw_working = True
                break
        print("Observed working/active state in UI:", saw_working)

        s2 = shots_dir / "02_custom_dev_working.png"
        page.screenshot(path=str(s2), full_page=False)
        print("Shot 2 (mid/working):", s2, s2.stat().st_size, "bytes")

        page.wait_for_timeout(8000)
        s3 = shots_dir / "03_custom_end_idle.png"
        page.screenshot(path=str(s3), full_page=False)
        print("Shot 3 (end):", s3, s3.stat().st_size, "bytes")

        ps_cmd = (
            "$os = Get-CimInstance Win32_OperatingSystem; "
            "$freeMB = [math]::Round($os.FreePhysicalMemory / 1024, 1); "
            "$totalMB = [math]::Round($os.TotalVisibleMemorySize / 1024, 1); "
            "Write-Host \"SYSTEM_RAM_FREE_MB=$freeMB TOTAL_MB=$totalMB\"; "
            "Get-Process -Name node,chrome,chromium -ErrorAction SilentlyContinue | "
            "Select-Object ProcessName, Id, @{N='RAM_MB';E={[math]::Round($_.WorkingSet64/1MB,1)}} | "
            "Format-Table -AutoSize"
        )
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True)
        print(res.stdout)

        browser.close()


if __name__ == "__main__":
    main()
