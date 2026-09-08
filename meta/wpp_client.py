from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from selenium.common.exceptions import TimeoutException, WebDriverException
from urllib.parse import urlparse
import time
import re


def _same_origin(current_url, expected_url):
    current = urlparse(str(current_url or ""))
    expected = urlparse(str(expected_url or ""))
    return bool(
        current.scheme in ("http", "https")
        and expected.netloc
        and current.netloc == expected.netloc
    )


class WhatsAppClient:
    def __init__(self, driver):
        self.driver = driver
        self.url = "https://web.whatsapp.com/"

    def _current_url(self):
        try:
            return self.driver.current_url or ""
        except Exception:
            return ""

    def _wait_current_url(self, expected_url, timeout=8, poll=0.25):
        deadline = time.monotonic() + max(0, timeout)

        while True:
            if _same_origin(self._current_url(), expected_url):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(poll)

    def _stop_loading(self):
        try:
            self.driver.execute_script("window.stop();")
        except Exception:
            pass

    def _navigate(self, url, page_load_timeout=45, settle_timeout=8):
        try:
            self.driver.set_page_load_timeout(page_load_timeout)
        except Exception:
            pass

        print(f"[WPP] Navegando a {url}")

        try:
            self.driver.execute_cdp_cmd("Page.navigate", {"url": url})
            if self._wait_current_url(url, timeout=settle_timeout):
                return True
            print(f"[WPP] CDP no cambio la URL. URL actual: {self._current_url() or 'about:blank'}")
        except WebDriverException as exc:
            print(f"[WPP] CDP Page.navigate fallo: {exc}")

        try:
            self.driver.execute_script("window.location.assign(arguments[0]);", url)
            if self._wait_current_url(url, timeout=settle_timeout):
                return True
            print(f"[WPP] JS location no cambio la URL. URL actual: {self._current_url() or 'about:blank'}")
        except WebDriverException as exc:
            print(f"[WPP] JS location fallo: {exc}")

        try:
            self.driver.get(url)
            if self._wait_current_url(url, timeout=2):
                return True
        except TimeoutException:
            print(f"[WPP] Timeout cargando {url}; se detiene la carga y se continua.")
            self._stop_loading()
            if self._wait_current_url(url, timeout=2):
                return True
        except WebDriverException as exc:
            print(f"[WPP] driver.get fallo: {exc}")

        print(f"[WPP] No se pudo navegar a WhatsApp. URL actual: {self._current_url() or 'about:blank'}")
        return False
    
    def iniciar(self, timeout=180):
        """Abre WhatsApp y espera login."""
        print("[WPP] Abriendo WhatsApp Web...")
        print("[WPP] Si es la primera vez, escanea el codigo QR.")

        if not self._navigate(self.url):
            return False
        
        try:
            selectores = [
                '[data-tab="3"]',
                'div[contenteditable="true"][data-tab="10"]',
                '[data-icon="search"]',
                'div[role="textbox"]',
                'div._2vDPL',
            ]
            
            elemento_encontrado = False
            tiempo_inicio = time.time()
            
            while not elemento_encontrado and (time.time() - tiempo_inicio) < timeout:
                for selector in selectores:
                    try:
                        elementos = self.driver.find_elements(By.CSS_SELECTOR, selector)
                        if elementos and elementos[0].is_displayed():
                            print(f"[WPP] Elemento detectado: {selector}")
                            elemento_encontrado = True
                            break
                    except:
                        continue
                
                if not elemento_encontrado:
                    time.sleep(1)
            
            if not elemento_encontrado:
                print("[WPP] Timeout: No se detectó inicio de sesión")
                return False
            
            print("[WPP] WhatsApp Web iniciado correctamente.")
            time.sleep(3)
            return True
            
        except Exception as e:
            print(f"[WPP] Error al iniciar: {e}")
            return False
    
    def volver(self):
        """Vuelve a WhatsApp."""
        self._navigate(self.url)
        time.sleep(3)
    
    def buscar_chat(self, nombre):
        """Busca y abre un chat."""
        try:
            print("[WPP] Buscando chat...")
            
            selectores_busqueda = [
                'div[aria-label*="búsqueda"]',
                'div[aria-label*="busqueda"]',
                'div[aria-label*="Buscar"]',
                'div[aria-label*="search"]',
                '[data-tab="3"]',
                'div[title="Buscar o empezar un chat nuevo"]',
                'div[contenteditable="true"][role="textbox"]',
                'p[class*="selectable-text"]',
            ]
            
            barra = None
            for selector in selectores_busqueda:
                try:
                    elementos = WebDriverWait(self.driver, 5).until(
                        EC.presence_of_all_elements_located((By.CSS_SELECTOR, selector))
                    )
                    for elem in elementos:
                        if elem.is_displayed():
                            barra = elem
                            print(f"[WPP] Barra de búsqueda encontrada: {selector}")
                            break
                    if barra:
                        break
                except:
                    continue
            
            if not barra:
                print("[WPP] No se encontró la barra de búsqueda")
                return False
            
            barra.click()
            time.sleep(0.5)
            
            ActionChains(self.driver).key_down(Keys.CONTROL).send_keys('a').key_up(Keys.CONTROL).perform()
            time.sleep(0.2)
            barra.send_keys(Keys.DELETE)
            time.sleep(0.3)
            
            # ChromeDriver no soporta algunos caracteres fuera de BMP (ej: ciertos emojis).
            nombre_busqueda = "".join(ch for ch in nombre if ord(ch) <= 0xFFFF).strip()
            if not nombre_busqueda:
                nombre_busqueda = str(nombre)

            barra.send_keys(nombre_busqueda)
            print("[WPP] Nombre de chat escrito en buscador.")
            time.sleep(2)

            try:
                # Esperar a que el resultado del chat aparezca y hacer clic
                print(f"[WPP] Buscando chat exacto: '{nombre_busqueda}'")
                chat_xpath = f"//span[contains(@title, '{nombre_busqueda}')]"
                
                chat_element = WebDriverWait(self.driver, 10).until(
                    EC.element_to_be_clickable((By.XPATH, chat_xpath))
                )
                
                print("[WPP] Chat encontrado, haciendo clic...")
                chat_element.click()
                
            except Exception as e:
                print(f"[WPP] No se pudo hacer clic en el chat. Intentando con Enter... (Error: {e})")
                try:
                    barra.send_keys(Keys.ENTER)
                    print("[WPP] Chat abierto con Enter.")
                except Exception:
                    print("[WPP] No se pudo abrir con Enter.")
                    return False
            
            time.sleep(2)
            return True
            
        except Exception as e:
            print(f"[WPP] Error buscando chat: {e}")
            return False

    def _contar_mensajes_chat(self):
        try:
            count = self.driver.execute_script(
                "return document.querySelectorAll('div.copyable-text[data-pre-plain-text]').length;"
            )
            return int(count or 0)
        except Exception:
            return 0

    def buscar_chat_robusto(self, nombre, reintentos=2):
        for intento in range(1, reintentos + 1):
            if self.buscar_chat(nombre):
                return True
            if intento < reintentos:
                print("[WPP] Reintentando tras recargar WhatsApp...")
                self.volver()
        return False

    def _scroll_chat_arriba(self):
        try:
            self.driver.execute_script(
                """
                let panel = null;

                const firstMsg = document.querySelector('div.copyable-text[data-pre-plain-text]');
                if (firstMsg) {
                    let current = firstMsg.parentElement;
                    while (current) {
                        if (current.scrollHeight > current.clientHeight + 40) {
                            panel = current;
                            break;
                        }
                        current = current.parentElement;
                    }
                }

                if (!panel) {
                    panel =
                        document.querySelector('div[data-testid="conversation-panel-body"]') ||
                        document.querySelector('#main div[tabindex="-1"]') ||
                        document.querySelector('#main');
                }

                if (!panel) return false;
                const jump = Math.max(panel.clientHeight * 0.9, 500);
                panel.scrollTop = Math.max(0, panel.scrollTop - jump);
                return true;
                """
            )
            time.sleep(0.6)
        except Exception:
            pass

    def obtener_ultimos_mensajes(self, limite=20, incluir_salientes=False, max_scrolls=8):
        """
        Lee los ultimos mensajes visibles del chat actual.
        Devuelve lista de dicts: {text, links, is_outgoing, raw_meta}.
        """
        try:
            limite = max(1, int(limite))
            max_scrolls = max(0, int(max_scrolls))
        except Exception:
            limite = 20
            max_scrolls = 8

        for _ in range(max_scrolls):
            if self._contar_mensajes_chat() >= limite:
                break
            self._scroll_chat_arriba()

        try:
            mensajes = self.driver.execute_script(
                """
                const nodes = Array.from(
                    document.querySelectorAll('div.copyable-text[data-pre-plain-text]')
                );
                return nodes.map((node) => {
                    const bubble = node.closest('div.message-in, div.message-out');
                    const bubbleClass = bubble ? (bubble.className || '') : '';
                    const isOutgoing = bubbleClass.includes('message-out');

                    const txtNodes = Array.from(node.querySelectorAll('span.selectable-text span'));
                    let text = txtNodes.map((x) => x.textContent || '').join('\\n').trim();
                    if (!text) {
                        text = (node.innerText || '').trim();
                    }

                    const links = Array.from(node.querySelectorAll('a[href]'))
                        .map((a) => a.href || '')
                        .filter(Boolean);

                    return {
                        text: text,
                        links: links,
                        is_outgoing: isOutgoing,
                        raw_meta: node.getAttribute('data-pre-plain-text') || ''
                    };
                });
                """
            ) or []
        except Exception as e:
            print(f"[WPP] Error leyendo mensajes: {e}")
            return []

        if not incluir_salientes:
            mensajes = [m for m in mensajes if not m.get("is_outgoing")]

        return mensajes[-limite:]
    
    def extraer_link(self, mensaje):
        """Extrae el link del mensaje."""
        urls = re.findall(r'https?://[^\s]+', mensaje)
        return urls[0] if urls else None
    
    def escribir_sin_link(self, mensaje):
        """Escribe el mensaje sin el link."""
        try:
            print("[WPP] Escribiendo mensaje (sin link)...")
            
            selectores_caja = [
                'div[contenteditable="true"][data-tab="10"]',
                'div[contenteditable="true"][role="textbox"]',
                'div[title="Escribe un mensaje"]',
                'footer div[contenteditable="true"]',
            ]
            
            caja = None
            for selector in selectores_caja:
                try:
                    elementos = WebDriverWait(self.driver, 10).until(
                        EC.presence_of_all_elements_located((By.CSS_SELECTOR, selector))
                    )
                    for elem in elementos:
                        if elem.is_displayed():
                            caja = elem
                            break
                    if caja:
                        break
                except:
                    continue
            
            if not caja:
                print("[WPP] No se encontró la caja de texto")
                return False, None
            
            # Extraer link
            link = self.extraer_link(mensaje)
            
            if not link:
                print("[WPP] No se encontró link en el mensaje")
                return False, None
            
            # Texto sin el link (mantener estructura pero quitar solo el link)
            texto_sin_link = mensaje.replace(link, "").strip()
            
            # Limpiar líneas vacías al final
            lineas = texto_sin_link.split('\n')
            while lineas and not lineas[-1].strip():
                lineas.pop()
            
            caja.click()
            time.sleep(0.3)
            
            # Escribir texto sin link
            for i, linea in enumerate(lineas):
                caja.send_keys(linea)
                if i < len(lineas) - 1:
                    ActionChains(self.driver).key_down(Keys.SHIFT).send_keys(Keys.ENTER).key_up(Keys.SHIFT).perform()
                    time.sleep(0.1)
            
            print("[WPP] Mensaje escrito (sin link)")
            return True, link
            
        except Exception as e:
            print(f"[WPP] Error escribiendo: {e}")
            return False, None
    
    def agregar_link_en_caja(self, link):
        """Agrega el link en la caja de texto con espacio antes."""
        try:
            selectores_caja = [
                'div[contenteditable="true"][data-tab="10"]',
                'div[contenteditable="true"][role="textbox"]',
                'footer div[contenteditable="true"]',
            ]
            
            caja = None
            for selector in selectores_caja:
                try:
                    elementos = self.driver.find_elements(By.CSS_SELECTOR, selector)
                    for elem in elementos:
                        if elem.is_displayed():
                            caja = elem
                            break
                    if caja:
                        break
                except:
                    continue
            
            if caja:
                # Ir al final
                caja.send_keys(Keys.END)
                time.sleep(0.2)
                
                # Agregar espacio + link (en la misma línea)
                caja.send_keys(" " + link)
                return True
            
            return False
            
        except Exception as e:
            print(f"[WPP] Error agregando link: {e}")
            return False
    
    def borrar_link_de_caja(self, link):
        """Borra el link de la caja de texto usando backspace."""
        try:
            selectores_caja = [
                'div[contenteditable="true"][data-tab="10"]',
                'div[contenteditable="true"][role="textbox"]',
                'footer div[contenteditable="true"]',
            ]
            
            caja = None
            for selector in selectores_caja:
                try:
                    elementos = self.driver.find_elements(By.CSS_SELECTOR, selector)
                    for elem in elementos:
                        if elem.is_displayed():
                            caja = elem
                            break
                    if caja:
                        break
                except:
                    continue
            
            if caja:
                # Ir al final
                caja.send_keys(Keys.END)
                time.sleep(0.2)
                
                # Borrar cada carácter del link + el espacio antes
                num_caracteres = len(link) + 1  # link + espacio
                
                for _ in range(num_caracteres):
                    caja.send_keys(Keys.BACKSPACE)
                    time.sleep(0.01)  # Pequeño delay entre cada backspace
                
                return True
            
            return False
            
        except Exception as e:
            print(f"[WPP] Error borrando link: {e}")
            return False
    
    def refrescar_preview_con_link(self, link, num_refrescos=5, delay=5):
        """
        Refresca el preview agregando y quitando el link múltiples veces.
        
        Args:
            link: URL del link
            num_refrescos: Número de veces a refrescar (default: 5)
            delay: Segundos entre cada refresco (default: 5)
        """
        print(f"\n[WPP] Refrescando preview {num_refrescos} veces (delay: {delay}s)...")
        
        for i in range(1, num_refrescos + 1):
            print(f"[WPP] Refresco {i}/{num_refrescos}")
            
            # Agregar link
            if self.agregar_link_en_caja(link):
                print(f"[WPP]   Link agregado")
                time.sleep(delay)
                
                # Borrar link
                if self.borrar_link_de_caja(link):
                    print(f"[WPP]   Link borrado")
                    if i < num_refrescos:  # No esperar después del último
                        time.sleep(1)
            else:
                print(f"[WPP]    Error en refresco {i}")
        
        # Agregar link final
        print(f"[WPP]  Agregando link final...")
        self.agregar_link_en_caja(link)
        time.sleep(2)
        
        print("[WPP]  Refrescos completados")
    
    def enviar(self):
        """Envia el mensaje (presiona Enter)."""
        try:
            print("[WPP] Enviando mensaje...")
            
            selectores_caja = [
                'div[contenteditable="true"][data-tab="10"]',
                'div[contenteditable="true"][role="textbox"]',
                'footer div[contenteditable="true"]',
            ]
            
            caja = None
            for selector in selectores_caja:
                try:
                    elementos = self.driver.find_elements(By.CSS_SELECTOR, selector)
                    for elem in elementos:
                        if elem.is_displayed():
                            caja = elem
                            break
                    if caja:
                        break
                except:
                    continue
            
            if caja:
                caja.send_keys(Keys.ENTER)
                print("[WPP]  Mensaje enviado")
                time.sleep(2)
                return True
            else:
                print("[WPP]  No se encontró la caja de texto")
                return False
                
        except Exception as e:
            print(f"[WPP] Error al enviar: {e}")
            return False
    
    def enviar_mensaje(self, grupo, mensaje, esperar_preview_flag=True, num_refrescos=5, delay_refresco=5):
        """
        Flujo completo: buscar, escribir (sin link), agregar/quitar link varias veces, enviar.
        
        Args:
            grupo: Nombre del chat/grupo
            mensaje: Texto completo con link
            esperar_preview_flag: Si True, refresca el preview antes de enviar
            num_refrescos: Número de veces que agrega/quita el link (default: 5)
            delay_refresco: Segundos entre cada refresco (default: 5)
        """
        if not self.buscar_chat_robusto(grupo):
            return False
        
        # Escribir mensaje sin link y obtener el link
        exito, link = self.escribir_sin_link(mensaje)
        
        if not exito or not link:
            print("[WPP]  Error al procesar mensaje")
            return False
        
        print(f"[WPP]  Link extraído: {link}")
        
        if esperar_preview_flag:
            # Refrescar preview
            self.refrescar_preview_con_link(
                link=link,
                num_refrescos=num_refrescos,
                delay=delay_refresco
            )
        else:
            # Solo agregar el link una vez
            self.agregar_link_en_caja(link)
            time.sleep(2)
        
        return self.enviar()

    def cerrar_busqueda(self):
        """Cierra panel de busqueda."""
        try:
            ActionChains(self.driver).send_keys(Keys.ESCAPE).perform()
            time.sleep(0.5)
        except:
            pass
