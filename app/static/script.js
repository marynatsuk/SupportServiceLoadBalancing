/* Реалізація toggle у front-end */

document.addEventListener("DOMContentLoaded", function() {

    const nav = document.querySelector("nav");
    const sidebarToggle = document.querySelector(".sidebar-toggle");

    if (nav && sidebarToggle) {
        
        sidebarToggle.addEventListener("click", () => {
            nav.classList.toggle("close");

            if (nav.classList.contains("close")) {
                localStorage.setItem("sidebarStatus", "close");
            } else {
                localStorage.setItem("sidebarStatus", "open");
            }
        });

        let getStatus = localStorage.getItem("sidebarStatus");
        if (getStatus === "close") {
            nav.classList.add("close");
        }
    }
});