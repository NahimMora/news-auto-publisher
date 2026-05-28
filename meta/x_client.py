from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
import time
import random

class XClient:
    def __init__(self, driver):
        self.driver = driver
        self.url_home = "https://x.com/home"
        self.url_compose = "https://x.com/compose/post"
    
    def _pausa_humana(self, min_seg=1, max_seg=3):
        time.sleep(random.uniform(min_seg, max_seg))
    
    def iniciar(self, timeout=120):
        self.driver.get(self.url_home)
        print("[X] Abriendo X (Twitter)...")
        print("[X] Si es la primera vez, inicia sesión manualmente.")
        
        try:
            WebDriverWait(self.driver, timeout).until(
                EC.presence_of_element_located((By.XPATH, 
                    '//a[@aria-label="Post"]|//a[@data-testid="SideNav_NewTweet_Button"]|//span[text()="Post"]'))
            )
            print("[X] ✓ Sesión iniciada correctamente")
            self._pausa_humana(2, 4)
            return True
        except Exception as e:
            print(f"[X] ✗ Error al iniciar: {e}")
            try:
                error_elements = self.driver.find_elements(By.XPATH, 
                    '//*[contains(text(), "Could not log you in")]|//*[contains(text(), "try again")]')
                if error_elements:
                    print("[X] ✗ Error de autenticación detectado")
            except:
                pass
            return False
    
    def cerrar_modales(self):
        """Cierra solo modales que NO sean el composer de posts"""
        try:
            # Buscar botones de cerrar, pero excluir el del composer
            cerrar_btns = self.driver.find_elements(By.XPATH, 
                '//button[@aria-label="Close" and not(ancestor::*[@data-testid="tweetTextarea_0"])]')
            
            modales_cerrados = 0
            for btn in cerrar_btns:
                if btn.is_displayed():
                    try:
                        # Verificar que no esté cerca del área de composición
                        location = btn.location
                        # Solo cerrar modales en la parte superior o inferior de la pantalla
                        if location['y'] < 100 or location['y'] > 600:
                            btn.click()
                            time.sleep(1)
                            modales_cerrados += 1
                            print("[X] ✓ Modal secundario cerrado")
                    except:
                        pass
            
            if modales_cerrados == 0:
                print("[X] ℹ️  No se encontraron modales secundarios para cerrar")
                
        except:
            pass
    
    def abrir_composer(self):
        try:
            self.driver.get(self.url_compose)
            self._pausa_humana(3, 5)
            
            try:
                error_elements = self.driver.find_elements(By.XPATH, 
                    '//*[contains(text(), "Could not log you in")]|//*[contains(text(), "Something went wrong")]')
                if error_elements:
                    print("[X] ✗ Error: Problema de sesión detectado")
                    return False
            except:
                pass
            
            return True
        except Exception as e:
            print(f"[X] ✗ Error abriendo composer: {e}")
            return False
    
    def escribir_mensaje(self, mensaje):
        try:
            # 1. Esperar a que desaparezca el mask/overlay primero
            try:
                print("[X] 🔄 Esperando a que desaparezca el overlay...")
                WebDriverWait(self.driver, 10).until(
                    EC.invisibility_of_element_located((By.XPATH, '//div[@data-testid="mask"]'))
                )
                print("[X] ✓ Overlay desaparecido")
            except:
                print("[X] ℹ️  No se detectó overlay o ya desapareció")
            
            # 2. Solo ahora intentar cerrar modales secundarios (NO el composer)
            print("[X] 🔄 Verificando modales secundarios...")
            self.cerrar_modales()
            
            # 3. Esperar que el campo de texto esté presente
            print("[X] 🔄 Esperando campo de texto...")
            caja = WebDriverWait(self.driver, 20).until(
                EC.presence_of_element_located((By.XPATH, '//div[@data-testid="tweetTextarea_0"]'))
            )
            
            # 4. Asegurar que el elemento esté visible en la pantalla
            print("[X] 🔄 Posicionando elemento...")
            self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", caja)
            time.sleep(2)
            
            # 5. Hacer foco en el elemento usando JavaScript
            print("[X] 🔄 Haciendo foco en el campo...")
            self.driver.execute_script("arguments[0].focus();", caja)
            time.sleep(1)
            
            # 6. Intentar hacer clic también (usando JavaScript para evitar interceptación)
            try:
                self.driver.execute_script("arguments[0].click();", caja)
                time.sleep(0.5)
            except Exception as e:
                print(f"[X] ⚠️  Advertencia en clic: {e}")
            
            # 7. Enviar el texto palabra por palabra
            print("[X] 🔄 Escribiendo mensaje...")
            lineas = mensaje.split('\n')
            
            for idx_linea, linea in enumerate(lineas):
                palabras = linea.split()
                for i, palabra in enumerate(palabras):
                    caja.send_keys(palabra)
                    if i < len(palabras) - 1:
                        caja.send_keys(' ')
                        time.sleep(random.uniform(0.05, 0.15))
                
                if idx_linea < len(lineas) - 1:
                    ActionChains(self.driver).key_down(Keys.SHIFT).send_keys(Keys.ENTER).key_up(Keys.SHIFT).perform()
                    time.sleep(0.1)
            
            self._pausa_humana(0.5, 1)
            print("[X] ✅ Mensaje escrito correctamente")
            return True
            
        except Exception as e:
            print(f"[X] ✗ Error escribiendo: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    def esperar_preview(self, timeout=35):
        selectores = [
            '//div[@data-testid="card.wrapper"]',
            '//div[contains(@data-testid, "card")]//img',
            '//div[contains(@class, "css-175oi2r")]//a[contains(@href, "http")]//img',
        ]
        
        print(f"[X] 🔄 Esperando preview (hasta {timeout} segundos)...")
        inicio = time.time()
        ultimo_mensaje = inicio
        
        while (time.time() - inicio) < timeout:
            if time.time() - ultimo_mensaje >= 5:
                transcurrido = int(time.time() - inicio)
                print(f"[X] ⏳ Esperando preview... {transcurrido}s / {timeout}s")
                ultimo_mensaje = time.time()
            
            for sel in selectores:
                try:
                    elementos = self.driver.find_elements(By.XPATH, sel)
                    for el in elementos:
                        if el.is_displayed():
                            print(f"[X] ✅ Preview detectado en {int(time.time() - inicio)}s")
                            self._pausa_humana(1, 2)
                            return True
                except:
                    continue
            time.sleep(0.5)
        
        print(f"[X] ⏱️  Timeout: No se detectó preview después de {timeout}s")
        return False
    
    def publicar(self):
        try:
            self._pausa_humana(0.5, 1)
            print("[X] 🔄 Buscando botón de publicar...")
            btn = WebDriverWait(self.driver, 10).until(
                EC.element_to_be_clickable((By.XPATH, 
                    '//button[@data-testid="tweetButton"]|//span[text()="Post"]/ancestor::button'))
            )
            btn.click()
            self._pausa_humana(3, 5)
            print("[X] ✅ Publicado correctamente")
            return True
        except Exception as e:
            print(f"[X] ✗ Error al publicar: {e}")
            return False
    
    def publicar_robusto(self):
        if self.publicar():
            return True

        print("[X] Reintentando click del boton con fallback...")
        selectores = [
            '//button[@data-testid="tweetButton" and @role="button"]',
            '//button[@data-testid="tweetButtonInline" and @role="button"]',
            '//span[text()="Post"]/ancestor::button[1]',
        ]

        for selector in selectores:
            try:
                btn = WebDriverWait(self.driver, 5).until(
                    EC.presence_of_element_located((By.XPATH, selector))
                )
                self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn)
                time.sleep(1)
                self.driver.execute_script("arguments[0].click();", btn)
                self._pausa_humana(3, 5)
                print("[X] Publicado correctamente (fallback)")
                return True
            except Exception:
                continue

        return False

    def publicar_mensaje(self, mensaje, esperar_preview_flag=True):
        print("\n[X] " + "="*60)
        print("[X] INICIANDO PUBLICACIÓN EN X")
        print("[X] " + "="*60)
        
        if not self.abrir_composer():
            print("[X] ✗ Error abriendo composer")
            return False
        
        if not self.escribir_mensaje(mensaje):
            print("[X] ✗ Error en escritura")
            return False
        
        if esperar_preview_flag:
            if self.esperar_preview():
                print("[X] ✓ Preview cargado")
            else:
                print("[X] ℹ️  Continuando sin preview")
        
        resultado = self.publicar_robusto()
        
        if resultado:
            print("[X] " + "="*60)
            print("[X] ✅ PUBLICACIÓN COMPLETADA EXITOSAMENTE")
            print("[X] " + "="*60 + "\n")
        else:
            print("[X] " + "="*60)
            print("[X] ✗ ERROR EN PUBLICACIÓN")
            print("[X] " + "="*60 + "\n")
        
        return resultado
    
    def volver_home(self):
        self.driver.get(self.url_home)
        self._pausa_humana(2, 3)
