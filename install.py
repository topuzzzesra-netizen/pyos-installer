import json
import os
import stat
import urllib.error
import urllib.request

RAM_LIMIT_MB = 128
MAX_DOWNLOAD_MB = 1024  # 1 GB üst sınır
BASE_DIR = "online_pyos_storage"

FOLDERS = [
    "veri",
    "uygulama_verisi",
    "indirilenler",
    "programlar",
    "isletim_sistemi",
]


class VirtualOS:

    def __init__(self, user_code: str):
        self.user_code = user_code.strip().upper()
        self.user_dir = os.path.join(BASE_DIR, self.user_code)
        self.state_file = os.path.join(self.user_dir, "state.json")

        # Sanal RAM (çıkışta sıfırlanır)
        self.ram_used_mb = 0.0
        self.processes = {}
        self.next_pid = 1

        self._init_storage()
        self.state = self._load_state()
        self.start_process("init_shell", 8.0)

    def _init_storage(self):
        for folder in FOLDERS:
            os.makedirs(os.path.join(self.user_dir, folder), exist_ok=True)

        if not os.path.exists(self.state_file):
            initial_state = {
                "installed": False,
                "readonly_paths": ["isletim_sistemi"],
            }
            readme_path = os.path.join(self.user_dir, "veri", "beni_oku.txt")
            with open(readme_path, "w", encoding="utf-8") as f:
                f.write(f"Kullanici Kodu: {self.user_code}\n")
            self._save_state_data(initial_state)
            self.set_readonly("isletim_sistemi", True)

    def _load_state(self) -> dict:
        with open(self.state_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        data.setdefault("installed", False)
        data.setdefault("readonly_paths", ["isletim_sistemi"])
        return data

    def _save_state_data(self, data: dict):
        with open(self.state_file, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def save_state(self):
        self._save_state_data(self.state)

    def is_readonly(self, rel_path: str) -> bool:
        norm = rel_path.replace("\\", "/").strip("/")
        for ro in self.state["readonly_paths"]:
            ro_norm = ro.replace("\\", "/").strip("/")
            if norm == ro_norm or norm.startswith(ro_norm + "/"):
                return True
        return False

    def set_readonly(self, rel_path: str, readonly: bool):
        norm = rel_path.replace("\\", "/").strip("/")
        full_path = os.path.join(self.user_dir, *norm.split("/"))

        if os.path.exists(full_path):
            mode = stat.S_IREAD if readonly else (stat.S_IREAD | stat.S_IWRITE)
            os.chmod(full_path, mode)

        ro_list = self.state["readonly_paths"]
        if readonly and norm not in ro_list:
            ro_list.append(norm)
        elif not readonly and norm in ro_list:
            ro_list.remove(norm)
        self.save_state()

    def start_process(self, name: str, ram_mb: float) -> bool:
        if self.ram_used_mb + ram_mb > RAM_LIMIT_MB:
            print(
                f"[RAM HATA] '{name}' baslatilamadi! "
                f"Limit: {RAM_LIMIT_MB} MB, Kullanilan: {self.ram_used_mb:.1f} MB"
            )
            return False
        pid = self.next_pid
        self.next_pid += 1
        self.processes[pid] = {"name": name, "ram_mb": ram_mb}
        self.ram_used_mb += ram_mb
        return True

    def stop_process(self, pid: int):
        proc = self.processes.pop(pid, None)
        if proc:
            self.ram_used_mb = max(0.0, self.ram_used_mb - proc["ram_mb"])
            print(f"[RAM] '{proc['name']}' (PID {pid}) kapatildi, RAM bosaltildi.")
        else:
            print("[HATA] PID bulunamadi.")

    def download_file(
        self,
        url: str,
        filename: str,
        declared_size_mb: float,
        target_folder: str = "indirilenler",
        readonly: bool = False,
    ):
        if target_folder not in FOLDERS:
            print(
                f"[HATA] Gecersiz klasor: {target_folder}. "
                f"Gecerliler: {', '.join(FOLDERS)}"
            )
            return

        rel_target = f"{target_folder}/{filename}"
        if self.is_readonly(rel_target):
            print(
                f"[SALT OKUNUR ENGEL] '{rel_target}' salt okunur oldugu icin yazilamaz!"
            )
            return

        if declared_size_mb <= 0 or declared_size_mb > MAX_DOWNLOAD_MB:
            print(
                f"[INDİRME REDDEDİLDİ] Boyut {declared_size_mb} MB. "
                f"En fazla {MAX_DOWNLOAD_MB} MB (1 GB) izin verilir."
            )
            return

        buffer_mb = min(16.0, max(1.0, declared_size_mb * 0.05))
        if not self.start_process(f"dl:{filename}", buffer_mb):
            return

        dest_path = os.path.join(self.user_dir, target_folder, filename)
        max_bytes = int(MAX_DOWNLOAD_MB * 1024 * 1024)
        downloaded_bytes = 0

        try:
            print(f"[AĞ] '{url}' adresinden '{rel_target}' konumuna indiriliyor...")
            with urllib.request.urlopen(url, timeout=15) as resp, open(
                dest_path, "wb"
            ) as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    downloaded_bytes += len(chunk)
                    if downloaded_bytes > max_bytes:
                        raise ValueError("1 GB indirme limiti asildi!")
                    out.write(chunk)

            if readonly:
                self.set_readonly(rel_target, True)

            print(
                f"[TAMAM] '{rel_target}' ({downloaded_bytes / 1024:.1f} KB) kaydedildi. "
                f"Salt okunur: {'EVET' if readonly else 'HAYIR'}"
            )
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            if os.path.exists(dest_path):
                os.remove(dest_path)
            print(f"[HATA] Indirme basarisiz: {e}")
        finally:
            pid_to_remove = None
            for pid, p in self.processes.items():
                if p["name"] == f"dl:{filename}":
                    pid_to_remove = pid
                    break
            if pid_to_remove is not None:
                self.stop_process(pid_to_remove)

    def setup_system(self, readonly_sys: bool = True):
        print("[KURULUM] Sistem klasorleri ve temel paket hazirlaniyor...")
        if self.start_process("setup_installer", 12.0):
            pkg_file = os.path.join(self.user_dir, "isletim_sistemi", "core.pkg")
            self.set_readonly("isletim_sistemi/core.pkg", False)
            with open(pkg_file, "w", encoding="utf-8") as f:
                f.write("Temel isletim sistemi paketi.\n")
            if readonly_sys:
                self.set_readonly("isletim_sistemi/core.pkg", True)
                self.set_readonly("isletim_sistemi", True)
            self.stop_process(max(self.processes.keys()))

        self.state["installed"] = True
        self.save_state()
        print("[KURULUM] Tamamlandi.")

    def delete_item(self, rel_path: str):
        norm = rel_path.replace("\\", "/").strip("/")
        if self.is_readonly(norm):
            print(
                f"[SALT OKUNUR ENGEL] '{norm}' salt okunur oldugu icin silinemez!"
            )
            return
        full_path = os.path.join(self.user_dir, *norm.split("/"))
        if os.path.isfile(full_path):
            os.remove(full_path)
            print(f"[SİLİNDİ] '{norm}'")
        else:
            print("[HATA] Dosya bulunamadi.")

    def flush_ram_on_exit(self):
        self.processes.clear()
        self.ram_used_mb = 0.0
        self.save_state()
        print(
            "[ÇIKIŞ] Sanal RAM bosaltildi. Klasorler, dosyalar ve salt okunur ayarlar duruyor."
        )


def main():
    code = input("Kullanici kodunu gir (orn. YUSUF01): ").strip() or "DEFAULT"
    os_sys = VirtualOS(code)

    print(
        f"Hos geldin! Kod: {os_sys.user_code} | Kurulum: {os_sys.state['installed']}"
    )
    print(
        "Komutlar: status, setup, run <ad> <mb>, kill <pid>, "
        "dl <url> <dosya> <mb> [klasor], rm <klasor/dosya>, ro <klasor/dosya> <e/h>, ls, exit"
    )

    while True:
        try:
            raw = input(f"{os_sys.user_code}@pyos:~$ ").strip()
        except (EOFError, KeyboardInterrupt):
            raw = "exit"

        if not raw:
            continue

        parts = raw.split()
        cmd = parts[0].lower()

        if cmd == "exit":
            os_sys.flush_ram_on_exit()
            break
        elif cmd == "status":
            print(
                f"Kullanici: {os_sys.user_code} | "
                f"RAM: {os_sys.ram_used_mb:.1f} / {RAM_LIMIT_MB} MB | "
                f"Acik Surec: {len(os_sys.processes)}"
            )
        elif cmd == "setup":
            secim = (
                input("isletim_sistemi klasoru salt okunur olsun mu? (e/h): ")
                .strip()
                .lower()
            )
            os_sys.setup_system(readonly_sys=(secim != "h"))
        elif cmd == "run" and len(parts) >= 3:
            name, mb = parts[1], float(parts[2])
            if os_sys.start_process(name, mb):
                print(f"[ÇALIŞIYOR] '{name}' ({mb} MB RAM)")
        elif cmd == "kill" and len(parts) == 2 and parts[1].isdigit():
            os_sys.stop_process(int(parts[1]))
        elif cmd == "dl" and len(parts) >= 4:
            url, fname, sz = parts[1], parts[2], float(parts[3])
            folder = parts[4] if len(parts) > 4 else "indirilenler"
            ro_secim = (
                input("Bu dosya salt okunur (readonly) olsun mu? (e/h): ")
                .strip()
                .lower()
            )
            os_sys.download_file(
                url, fname, sz, target_folder=folder, readonly=(ro_secim == "e")
            )
        elif cmd == "rm" and len(parts) == 2:
            os_sys.delete_item(parts[1])
        elif cmd == "ro" and len(parts) == 3 and parts[2].lower() in ("e", "h"):
            os_sys.set_readonly(parts[1], parts[2].lower() == "e")
            print(f"[AYAR] '{parts[1]}' salt okunur: {parts[2].lower() == 'e'}")
        elif cmd == "ls":
            for folder in FOLDERS:
                ro_tag = " [RO]" if os_sys.is_readonly(folder) else ""
                print(f"  {folder}/{ro_tag}")
                f_dir = os.path.join(os_sys.user_dir, folder)
                for fn in sorted(os.listdir(f_dir)):
                    rel = f"{folder}/{fn}"
                    f_ro = " [RO]" if os_sys.is_readonly(rel) else ""
                    print(f"    - {fn}{f_ro}")
        else:
            print("[KOMUT] Bilinmeyen veya eksik parametreli komut.")


if __name__ == "__main__":
    main()
