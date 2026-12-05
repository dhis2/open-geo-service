// GeoService's additions to the openEO Web Editor, loaded with geoservice.css.
//
// The editor is at <instance>/openeo/, so '../' is the instance's start page under any prefix.
var settings = window.geoserviceEditor || {};

// With authentication off there is no one to sign out; geoservice.css hides Logout.
if (settings.authentication === false) {
	document.documentElement.setAttribute('data-geoservice-authentication', 'off');
}

document.addEventListener('click', function (event) {
	var target = event.target;
	if (!(target instanceof Element)) {
		return;
	}
	// The logo and the instance's name lead to the start page, as on the instance's other pages.
	// The editor's name and version beside them keep opening its About dialog.
	if (target.closest('.logo img, .logo h2') && !target.closest('.version')) {
		window.location.href = '../';
		return;
	}
	// The editor never shows its own sign-in: Login, in the user menu or in a guest's workspace
	// pane, is the instance's sign-in page, which comes back here, and Logout is the instance's
	// sign-out, which ends the session the editor uses.
	var item = target.closest('#UserMenu a.item');
	if ((item && item.querySelector('.fa-sign-in-alt')) || target.closest('.login-message a')) {
		event.preventDefault();
		event.stopPropagation();
		var here = window.location.pathname + window.location.search;
		window.location.href = '../sign-in?next=' + encodeURIComponent(here);
	}
	else if (item && item.querySelector('.fa-sign-out-alt') && settings.authentication) {
		event.preventDefault();
		event.stopPropagation();
		var form = document.createElement('form');
		form.method = 'post';
		form.action = '../sign-out';
		document.body.appendChild(form);
		form.submit();
	}
}, true);
