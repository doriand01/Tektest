from selenium import webdriver
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException

from selenium.webdriver.chrome.options import Options as ChromeOptions

options = ChromeOptions()
options.add_argument("--headless")


import json

driver= webdriver.Chrome(options=options)
short_wait = WebDriverWait(driver, 5)
long_wait = WebDriverWait(driver, 15)



def navigate_to_dashboard(uname, pwd):

    driver.get("https://shop.tekmetric.com")
    login_email = long_wait.until(EC.presence_of_element_located((By.NAME, "email")))
    login_password = driver.find_element(By.NAME, "password")
    login_email.send_keys(uname)
    login_password.send_keys(pwd)
    login_password.send_keys(Keys.RETURN)

    shop_link = long_wait.until(
        EC.element_to_be_clickable((By.PARTIAL_LINK_TEXT, "G&C Tire and Auto"))
    )

    shop_link.click()


def scrape_ROs():

    ro_links = short_wait.until(
        EC.presence_of_all_elements_located((By.CSS_SELECTOR, "[data-repair-order-id]"))
    )
    repair_order_count = len(ro_links)
    histories = {}

    for i in range(repair_order_count):
        services, items, date, mileage = None, None, None, None
        service_history = []
        if i == 0:
            link = ro_links[i]
            link.click()
        if i > 0:
            ro_links = short_wait.until(
                EC.presence_of_all_elements_located((By.CSS_SELECTOR, "[data-repair-order-id]"))
            )
            link = ro_links[i]
            link.click()
        vehicle = short_wait.until(EC.presence_of_element_located(
            (By.XPATH, "//h2"))).text.split("\n", 1)[0].split(": ")[1]
        ro_number = int(driver.find_element(By.XPATH, "//h2").text.split("#")[1].split(":")[0])
        carfax_button = short_wait.until(EC.element_to_be_clickable(
            (By.XPATH,
             "//*[contains(@class, 'pendo-ro-carfax')]"
             "/following-sibling::*[normalize-space(.)='View']"
             )))
        carfax_button.click()
        dialog_body = short_wait.until(
            EC.presence_of_element_located(
                (By.CSS_SELECTOR, "[data-cy='dialog-content']")
            )
        )

        try:
            tbody = short_wait.until(EC.presence_of_element_located((
                By.XPATH,
                "//tbody"
            )))

            rows = short_wait.until(lambda d: dialog_body.find_elements(
                By.XPATH,
                ".//table[.//th[normalize-space()='Odometer'] and .//th[normalize-space()='Description']]//tbody//tr[td]"
            ))

            for row in rows:
                services = row.text
                items = services.split("\n")
                date, mileage = items[0].split(" ")
                items.pop(0)

                service_history.append({
                    "date": date,
                    "mileage": mileage,
                    "services": items
                })

            histories[ro_number] = {
                "vehicle": vehicle,
                "service_history": service_history
            }
            driver.back()

        except TimeoutException:
            driver.back()
            continue

    return histories




print('hi')